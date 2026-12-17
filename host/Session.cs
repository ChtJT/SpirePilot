using MegaCrit.Sts2.Core.Commands;
using MegaCrit.Sts2.Core.Entities.RestSite;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Helpers;
using MegaCrit.Sts2.Core.Modding;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Multiplayer.Serialization;
using MegaCrit.Sts2.Core.Random;
using MegaCrit.Sts2.Core.Rewards;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;
using MegaCrit.Sts2.Core.Saves;
using MegaCrit.Sts2.Core.Saves.Test;
using MegaCrit.Sts2.Core.TestSupport;
using MegaCrit.Sts2.Core.Unlocks;

namespace SpirePilot;

internal sealed class Session(RunState run, Decisions ui)
{
    private static RunManager Game => RunManager.Instance;

    public static async Task Play(TextWriter output, string seed, string character, int level, string locale, string pack)
    {
        TestMode.TurnOnInternal();
        typeof(ModManager).GetProperty("State")!.SetValue(null, ModManagerState.Skipped);
        AssemblyInfo.Init();
        ModelDb.Init();
        ModelIdSerializationCache.Init();
        var saves = new SaveManager(new MockGodotFileIo("volatile"), true);
        SaveManager.MockInstanceForTesting(saves);
        saves.InitProfileId(1);
        saves.InitSettingsDataForTest();
        saves.InitPrefsDataForTest();
        saves.InitProgressData();
        Language.Load(pack, locale);
        var roster = character.Split(',');
        if (roster.Length is < 1 or > 4) throw new ArgumentException("Choose 1 to 4 characters.");
        var team = roster.Select((name, i) =>
        {
            var model = ModelDb.AllCharacters.FirstOrDefault(c => c.GetType().Name.Equals(name, StringComparison.OrdinalIgnoreCase))
                ?? throw new ArgumentException("Unknown character: " + name);
            return Player.CreateForNewRun(model, UnlockState.all, (ulong)i + 1);
        }).ToList();
        var rng = new Rng(StringHelper.GetDeterministicHashCode(seed));
        var acts = ActModel.GetRandomList(rng, UnlockState.all, false).Select(a => a.ToMutable()).ToList();
        var state = RunState.CreateForNewRun(team, acts, [], GameMode.Standard, false, level, seed);
        var port = new Decisions(output, state);
        var session = new Session(state, port);
        Game.SetUpNewSingleplayer(state, false, null);
        Game.Launch();
        using var subscription = MegaCrit.Sts2.Core.CardSelection.CardSelectorStack.SetTestSelector(port);
        RewardsSet.testSelector = session.Claim;
        await Game.FinalizeStartingRelics();
        await Game.EnterAct(0, false);
        await session.Navigate();
    }

    private async Task Claim(RewardsSet rewards)
    {
        var hero = rewards.Player;
        ui.Focus(hero);
        var sync = Game.RewardsSetSynchronizer;
        // Event rewards cache the local seat independently of LocalContext.
        var field = sync.GetType().GetField("_localPlayerId",
            System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance)
            ?? throw new MissingFieldException("RewardsSetSynchronizer._localPlayerId");
        var previous = field.GetValue(sync);
        try
        {
            field.SetValue(sync, hero.NetId);
            foreach (var reward in rewards.Rewards.ToArray())
            {
                if (reward is PotionReward && !hero.HasOpenPotionSlots) continue;
                await sync.SelectLocalReward(reward);
            }
            if (!sync.IsRewardsSetCompleted(rewards)) sync.SkipLocalRewardsSet();
        }
        finally { field.SetValue(sync, previous); }
    }

    private async Task Navigate()
    {
        bool Alive() => run.Players.Any(p => p.Creature.IsAlive);
        while (Alive())
        {
            var room = run.CurrentRoom;
            switch (room)
            {
                case MapRoom:
                    break;
                case EventRoom:
                    await new EventChoices(run, ui).Visit();
                    break;
                case CombatRoom combat:
                    Console.Error.WriteLine($"Entering {combat.Encounter.Id}");
                    await new Battle(run, ui).Fight(combat);
                    ui.Focus(run.Players[0]);
                    if (!Alive()) break;
                    foreach (var guest in run.Players.Skip(1).Where(p => p.Creature.IsAlive))
                    {
                        ui.Focus(guest);
                        var set = new RewardsSet(guest, Game.RewardsSetSynchronizer).WithRewardsFromRoom(combat);
                        await set.GenerateWithoutOffering();
                        foreach (var reward in set.Rewards.ToArray())
                        {
                            if (reward is PotionReward && !guest.HasOpenPotionSlots) continue;
                            await reward.SelectUnsynchronized();
                        }
                    }
                    ui.Focus(run.Players[0]);
                    await combat.OfferRoomEndRewards();
                    break;
                case RestSiteRoom:
                    foreach (var player in run.Players.Where(p => p.Creature.IsAlive))
                    {
                        ui.Focus(player);
                        await Camp(player);
                    }
                    break;
                case MerchantRoom:
                    foreach (var player in run.Players.Where(p => p.Creature.IsAlive))
                    {
                        ui.Focus(player);
                        await Store.Visit(player, ui);
                    }
                    Game.MerchantSynchronizer.OnMerchantExited();
                    break;
                case TreasureRoom:
                    Treasure();
                    break;
                default:
                    throw new NotSupportedException($"Unexpected room: {room}");
            }
            if (!Alive()) break;
            // Rotate the route captain by floor, then restore the host identity
            // before invoking the game transition.
            ui.Focus(run.Players[0]);
            if (run.CurrentRoom != room) continue;
            var point = run.CurrentMapPoint ?? run.Map.StartingMapPoint;
            var next = point.Children.OrderBy(p => p.coord.col).ToArray();
            if (next.Length == 0)
            {
                if (point != run.Map.BossMapPoint && point != run.Map.SecondBossMapPoint)
                    throw new InvalidOperationException($"No route from {point}.");
                if (run.CurrentActIndex + 1 >= run.Acts.Count) break;
                await Game.EnterNextAct();
                // Subsequent acts can open on the map before its Ancient has
                // been visited. Enter that point so the game handles arrivals,
                // healing and per-player gifts before selecting a path.
                if (run.CurrentRoom is MapRoom && run.CurrentMapPoint is null)
                    await Game.EnterMapCoord(run.Map.StartingMapPoint.coord);
                continue;
            }
            if (room is not MapRoom) Game.Proceed();
            var paths = next.Select(p => new Option("move", p.PointType.ToString(), $"{p.coord.col},{p.coord.row}")).ToArray();
            var map = run.Map.GetAllMapPoints().Select(p => new
            {
                x = p.coord.col,
                y = p.coord.row,
                room = p.PointType.ToString(),
                exits = p.Children.Select(c => new[] { c.coord.col, c.coord.row })
            });
            var living = run.Players.Where(p => p.Creature.IsAlive).ToArray();
            ui.Focus(living[Math.Max(0, run.TotalFloor - 1) % living.Length]);
            var choice = ui.Ask("route", paths, new { map, x = point.coord.col, y = point.coord.row })[0];
            ui.Focus(run.Players[0]);
            await Game.EnterMapCoord(next[choice].coord);
        }
        ui.Ask("done", [], new { won = Alive() }, 0, 0);
    }

    private sealed class TargetedMend(Player owner, Player target) : RestSiteOption(owner)
    {
        public override string OptionId => "MEND";

        public override async Task<bool> OnSelect()
        {
            await CreatureCmd.Heal(target.Creature, MendRestSiteOption.GetHealAmount(target));
            return true;
        }
    }

    private async Task Camp(Player player)
    {
        // The game removes spent options. Some relics leave additional options
        // available, and the room waits until every seat has finished or left.
        var sync = Game.RestSiteSynchronizer;
        var initial = sync.GetOptionsForPlayer(player).Count;
        for (int count = 0; count < initial; count++)
        {
            if (sync.GetOptionsForPlayer(player).Count == 0) return;
            if (await CampAction(player, count > 0)) continue;
            var field = sync.GetType().GetField("_localPlayerId",
                System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance)
                ?? throw new MissingFieldException("RestSiteSynchronizer._localPlayerId");
            var previous = field.GetValue(sync);
            try
            {
                field.SetValue(sync, player.NetId);
                sync.BeforeLocalRestSiteExited();
            }
            finally { field.SetValue(sync, previous); }
            return;
        }
    }

    private async Task<bool> CampAction(Player player, bool optional)
    {
        var sync = Game.RestSiteSynchronizer;
        var actions = new List<(Option Option, int Index, Player? Target)>();
        var options = sync.GetOptionsForPlayer(player);
        for (int i = 0; i < options.Count; i++)
        {
            var option = options[i];
            if (!option.IsEnabled) continue;
            if (option is MendRestSiteOption)
            {
                // Native target selection expects a scene node. Route the explicit seat to
                // the game's own heal calculation and command, without creating a scene.
                foreach (var ally in run.Players.Where(p => p != player && p.Creature.IsAlive))
                {
                    var amount = MendRestSiteOption.GetHealAmount(ally);
                    actions.Add((new("camp", option.OptionId, $"+{amount} HP", Ally: ally.NetId), i, ally));
                }
            }
            else actions.Add((new("camp", option.OptionId, Decisions.Label(option.Description)), i, null));
        }
        if (actions.Count == 0) return false;
        var choice = ui.Ask("camp", actions.Select(a => a.Option).ToArray(), min: optional ? 0 : 1);
        if (choice.Length == 0) return false;
        var (_, index, target) = actions[choice[0]];
        if (target != null)
        {
            // Run the replacement through the regular synchronizer: it tracks which
            // participants have finished and will only leave camp once all are ready.
            ((IList<RestSiteOption>)options)[index] = new TargetedMend(player, target);
        }
        var choose = sync.GetType().GetMethod("ChooseOption",
            System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)!;
        if (!await (Task<bool>)choose.Invoke(sync, [player, index])!)
            throw new InvalidOperationException("Camp option failed.");
        return true;
    }

    private void Treasure()
    {
        var sync = Game.TreasureRoomRelicSynchronizer;
        // Since 0.115 a vote carries the round number. The synchronizer has
        // no public current-round getter. Older builds only take two arguments.
        var pick = sync.GetType().GetMethod("OnPicked")!;
        var round = pick.GetParameters().Length == 3 ? sync.GetType().GetField("_currentRound",
            System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)
            ?? throw new NotSupportedException("Unknown relic voting protocol.") : null;
        do
        {
            var relics = (sync.CurrentRelics ?? []).Select(r => new Option("relic", Decisions.Label(r.Title),
                Decisions.Label(r.DynamicDescription), Key: r.Id.Entry)).ToArray();
            if (relics.Length == 0) { sync.CompleteWithNoRelics(); return; }
            var index = round?.GetValue(sync);
            foreach (var player in run.Players)
            {
                if (sync.CurrentRelics == null || !Equals(index, round?.GetValue(sync))) break;
                ui.Focus(player);
                var choice = ui.Ask("treasure", relics, null, 0, 1);
                int? vote = choice.Length == 0 ? null : choice[0];
                pick.Invoke(sync, round == null ? [player, vote] : [player, vote, index]);
            }
            if (Equals(index, round?.GetValue(sync))) break;
        } while (sync.CurrentRelics != null);
    }
}
