using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Commands;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Entities.Potions;
using MegaCrit.Sts2.Core.MonsterMoves.Intents;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;

namespace SpirePilot;

internal sealed class Battle(RunState run, Decisions ui)
{
    private static CombatManager Combat => CombatManager.Instance;
    private static async Task Settle()
    {
        await RunManager.Instance.ActionExecutor.FinishedExecutingActions();
        Godot.GD.EnsureHealthy();
    }

    private int turnSerial;

    private void OnTurnStarted(CombatState state)
    {
        if (state.CurrentSide == CombatSide.Player) Interlocked.Increment(ref turnSerial);
    }

    public async Task Fight(CombatRoom room)
    {
        using var effects = new BattleEffects(room.CombatState.Enemies);
        var completed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        void Ended(CombatRoom finished)
        {
            if (ReferenceEquals(finished, room)) completed.TrySetResult();
        }
        Combat.CombatEnded += Ended;
        Combat.TurnStarted += OnTurnStarted;
        try
        {
            bool underway = Combat.IsInProgress || Combat.IsStarting || Combat.IsEnding;
            await PlayTurns(room.CombatState);
            // HP and IsInProgress can change while the turn is still removing
            // combat listeners. Wait before generating rewards or the defeat view.
            if (underway) await completed.Task;
            await Settle();
        }
        finally
        {
            Combat.TurnStarted -= OnTurnStarted;
            Combat.CombatEnded -= Ended;
        }
    }

    private async Task PlayTurns(CombatState state)
    {
        int turn = -1;
        var passed = new HashSet<Player>();
        int cursor = 0;
        bool sent = false;
        // A lethal hit can briefly leave the entire party at zero HP before a
        // revival effect resolves. Only the combat lifecycle ends this loop.
        while (true)
        {
            await Settle();
            if (!Combat.IsInProgress && !Combat.IsStarting) break;
            // An extra player turn can begin without advancing RoundNumber.
            int current = Volatile.Read(ref turnSerial);
            if (turn != current)
            {
                passed.Clear();
                sent = false;
                cursor = 0;
                turn = current;
            }
            if (sent || state.CurrentSide != CombatSide.Player || Combat.PlayerActionsDisabled || Combat.IsEnding || Combat.IsStarting)
            {
                await Task.Delay(2);
                continue;
            }
            var extra = Combat.PlayersTakingExtraTurn;
            var acting = run.Players.Where(p => p.Creature.IsAlive && (extra.Count == 0 || extra.Contains(p))).ToArray();
            var ready = acting.Where(p => !passed.Contains(p)).ToList();
            if (ready.Count == 0)
            {
                // A queued enemy action can finish the run while Settle awaits it.
                var lead = acting.FirstOrDefault();
                if (lead == null)
                {
                    await Task.Delay(2);
                    continue;
                }
                ui.Focus(lead);
                sent = true;
                PlayerCmd.EndTurn(lead, false);
                continue;
            }
            var hero = ready.FirstOrDefault(p => run.GetPlayerSlotIndex(p) >= cursor) ?? ready[0];
            var player = hero.PlayerCombatState;
            if (player?.Phase != PlayerTurnPhase.Play)
            {
                await Task.Delay(2);
                continue;
            }
            ui.Focus(hero);
            var enemies = state.HittableEnemies.ToArray();
            var choices = new List<Option>();
            var actions = new List<Action>();
            IEnumerable<(Creature? target, int? index)> Targets(TargetType type)
            {
                if (type == TargetType.AnyEnemy)
                {
                    for (int i = 0; i < enemies.Length; i++) yield return (enemies[i], i);
                }
                else if (type is TargetType.AnyPlayer or TargetType.AnyAlly)
                {
                    foreach (var member in run.Players.Where(p => p.Creature.IsAlive))
                        yield return (member.Creature, null);
                }
                else yield return (null, null);
            }
            var hand = player.Hand.Cards.ToList();
            foreach (var card in hand.Where(c => c.CanPlay()))
            {
                foreach (var (target, index) in Targets(card.TargetType))
                {
                    if (!card.CanPlayTargeting(target)) continue;
                    var option = Decisions.Card(card, "play", index, target)
                        with
                    { Slot = hand.IndexOf(card) + 1 };
                    if (target?.Player is { } ally)
                        option = option with { Ally = ally.NetId };
                    choices.Add(option);
                    actions.Add(() =>
                    {
                        if (!card.TryManualPlay(target)) throw new InvalidOperationException($"Cannot play {card.Id}.");
                    });
                }
            }
            if (hero.CanUseOrRemovePotions)
            {
                foreach (var potion in hero.Potions.Where(p => p.Usage is PotionUsage.AnyTime or PotionUsage.CombatOnly))
                {
                    foreach (var (target, index) in Targets(potion.TargetType))
                    {
                        var recipient = potion.TargetType == TargetType.Self ? hero.Creature : target;
                        if (!potion.IsValidTarget(recipient)) continue;
                        string name = Decisions.Label(potion.Title);
                        choices.Add(new("potion", name, Decisions.Label(potion.DynamicDescription),
                            Target: index, Key: potion.Id.Entry, Ally: target?.Player?.NetId));
                        actions.Add(() => potion.EnqueueManualUse(recipient));
                    }
                }
            }
            choices.Add(new("end", "End turn"));
            actions.Add(() => passed.Add(hero));
            var detail = new
            {
                round = state.RoundNumber,
                player.Energy,
                player.Stars,
                arrows = player.Arrows.Count > 0 ? (int?)player.AvailableArrowCount : null,
                arrowSlots = player.Arrows.Count > 0 ? (int?)player.Arrows.Count : null,
                hand = hand.Select(c => c.Title),
                enemies = enemies.Select(e => new
                {
                    e.Name,
                    hp = e.CurrentHp,
                    e.Block,
                    intents = e.Monster?.NextMove?.Intents.Select(intent => new
                    {
                        type = intent.IntentType.ToString(),
                        damage = intent is AttackIntent attack ? attack.GetTotalDamage(state.PlayerCreatures, e) : 0
                    }),
                    powers = e.Powers.Select(p => new { name = Decisions.Label(p.Title), key = p.Id.Entry, p.Amount })
                })
            };
            int pick = ui.Ask("battle", choices, detail)[0];
            actions[pick]();
            cursor = (run.GetPlayerSlotIndex(hero) + 1) % run.Players.Count;
        }
        await Settle();
    }
}
