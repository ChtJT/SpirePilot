using System.Text.Json;
using MegaCrit.Sts2.Core.Entities.CardRewardAlternatives;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Localization;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Runs;
using MegaCrit.Sts2.Core.TestSupport;

namespace SpirePilot;

internal record Option(string Op, string Name, string? Text = null, int? Target = null,
    int? Cost = null, string? Category = null, Dictionary<string, int>? Stats = null,
    int? Slot = null, string? Key = null, int? Stars = null, ulong? Ally = null, int[]? Area = null,
    int? PreviewDamage = null, int? PreviewBlock = null, int? CardCost = null, bool? Colorless = null);

internal sealed class Decisions(TextWriter wire, RunState run) : ICardSelector
{
    public Player Active { get; private set; } = run.Players[0];

    public void Focus(Player player)
    {
        Active = player;
        MegaCrit.Sts2.Core.Context.LocalContext.NetId = player.NetId;
    }

    private readonly object gate = new();
    private int serial;
    private string? cause;
    private static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull
    };

    public static string Label(LocString? value)
    {
        if (value == null) return "";
        try { return value.GetFormattedText(); }
        catch (Exception e) when (e is not OutOfMemoryException)
        {
            // A missing localization variable should not expose an internal resource key.
            Console.Error.WriteLine($"Could not format {value.LocEntryKey}: {e.Message}");
            return "";
        }
    }

    public static Option Card(CardModel card, string op, int? target = null,
        MegaCrit.Sts2.Core.Entities.Creatures.Creature? recipient = null)
    {
        var text = card.GetDescriptionForPile(op == "play" ? PileType.Hand : PileType.Deck, recipient);
        // Preview each recipient on an isolated copy so that the next option
        // does not inherit the previous target's vulnerability or block values.
        var vars = card.DynamicVars;
        if (op == "play")
        {
            vars = vars.Clone(card);
            card.UpdateDynamicVarPreview(CardPreviewMode.Normal, recipient, vars);
        }
        var stats = vars.Values.ToDictionary(x => x.Name, x => op == "play" ? (int)x.PreviewValue : (int)x.BaseValue);
        int? Changed(string key)
        {
            if (op != "play" || !vars.TryGetValue(key, out var value)) return null;
            return value.BaseValue != value.PreviewValue ? (int)value.PreviewValue : null;
        }
        var stars = card.CurrentStarCost;
        return new(op, card.Title, text, target, card.EnergyCost.GetResolved(), card.Type.ToString(),
            stats, Key: card.Id.Entry, Stars: stars > 0 ? stars : null,
            PreviewDamage: Changed("Damage") ?? Changed("CalculatedDamage"),
            PreviewBlock: Changed("Block") ?? Changed("CalculatedBlock"),
            Colorless: card.Pool?.IsColorless == true ? true : null);
    }

    // The engine can ask for another selection while an action is in flight.
    // Keep the original call stack alive until the client answers this prompt.
    public int[] Ask(string kind, IReadOnlyList<Option> choices, object? detail = null,
        int min = 1, int max = 1, Player? chooser = null)
    {
        lock (gate)
        {
            Godot.GD.EnsureHealthy();
            max = Math.Min(max, choices.Count);
            if (min > max || min < 0) throw new InvalidOperationException($"No valid choice for {kind}.");
            int id = ++serial;
            var hero = chooser ?? Active;
            var party = run.Players.Select(p => new
            {
                seat = p.NetId,
                hero = p.Character.GetType().Name,
                hp = p.Creature.CurrentHp,
                maxHp = p.Creature.MaxHp,
                block = p.Creature.Block,
                gold = p.Gold,
                energy = p.PlayerCombatState?.Energy,
                deckSize = p.Deck.Cards.Count,
                handSize = p.PlayerCombatState?.Hand.Cards.Count,
                hand = p.PlayerCombatState?.Hand.Cards.Select(c => c.Title),
                stars = p.PlayerCombatState?.Stars,
                draw = p.PlayerCombatState?.DrawPile.Cards.Count,
                discard = p.PlayerCombatState?.DiscardPile.Cards.Count,
                orbs = p.PlayerCombatState?.OrbQueue.Orbs.Select(o => Label(o.Title)),
                pets = p.PlayerCombatState?.Pets.Select(c => new { c.Name, hp = c.CurrentHp }),
                powers = p.Creature.Powers.Select(x => new { name = Label(x.Title), x.Amount }),
                deck = p.Deck.Cards.Select(c => c.Title),
                relics = p.Relics.Select(r => Label(r.Title)),
                potions = p.Potions.Select(x => Label(x.Title))
            });
            var player = new
            {
                hero = hero.Character.GetType().Name,
                hp = hero.Creature.CurrentHp,
                maxHp = hero.Creature.MaxHp,
                block = hero.Creature.Block,
                gold = hero.Gold,
                deck = hero.Deck.Cards.Select(c => c.Title),
                // Locale-independent summaries of the player's *collection*.
                // Never enumerate the combat draw pile to construct features.
                deckIds = hero.Deck.Cards.Select(c => c.Id.Entry).Order(StringComparer.Ordinal),
                colorlessIds = hero.Deck.Cards.Where(c => c.Pool?.IsColorless == true)
                    .Select(c => c.Id.Entry).Order(StringComparer.Ordinal),
                deckTypes = hero.Deck.Cards.GroupBy(c => c.Type.ToString()).ToDictionary(g => g.Key, g => g.Count()),
                orbs = hero.PlayerCombatState?.OrbQueue.Orbs.Select(o => o.Id.Entry),
                pets = hero.PlayerCombatState?.Pets.Select(c => c.CurrentHp),
                relics = hero.Relics.Select(r => Label(r.Title)),
                relicIds = hero.Relics.Select(r => r.Id.Entry).Order(StringComparer.Ordinal),
                potions = hero.Potions.Select(p => Label(p.Title)),
                powers = hero.Creature.Powers.Select(p => new { name = Label(p.Title), key = p.Id.Entry, p.Amount })
            };
            wire.WriteLine(JsonSerializer.Serialize(new
            {
                kind,
                id,
                min,
                max,
                act = run.CurrentActIndex + 1,
                floor = run.TotalFloor,
                player,
                choices,
                detail,
                seat = hero.NetId,
                party
            }, Json));
            if (kind == "done") return [];
            while (true)
            {
                var line = Console.ReadLine();
                if (line is null) Environment.Exit(0);
                try
                {
                    var reply = JsonSerializer.Deserialize<Reply>(line, Json);
                    if (reply?.Id == id && reply.Pick is { } picks &&
                        picks.Length >= min && picks.Length <= max &&
                        picks.Distinct().Count() == picks.Length &&
                        picks.All(i => i >= 0 && i < choices.Count))
                    {
                        if (kind != "select")
                        {
                            var source = picks.Length == 0 ? null : choices[picks[0]];
                            cause = source?.Key ?? source?.Name;
                        }
                        return picks;
                    }
                }
                catch (JsonException) { }
                wire.WriteLine(JsonSerializer.Serialize(new { kind = "invalid", id }));
            }
        }
    }

    private sealed record Reply(int Id, int[]? Pick);

    // An end-of-turn effect can ask every player to choose from their own
    // cards while the host is still the engine's acting player. Only change
    // the recipient of the prompt, leaving the in-flight game context intact.
    private static Player? OwnerFor(IReadOnlyList<CardModel> cards)
    {
        if (cards.Count == 0 || !cards[0].IsMutable || cards[0].Owner is not { } owner) return null;
        return cards.All(c => c.IsMutable && c.Owner == owner) ? owner : null;
    }

    public Task<IEnumerable<CardModel>> GetSelectedCards(IEnumerable<CardModel> options, int minSelect, int maxSelect)
    {
        var cards = options.ToList();
        var picks = Ask("select", cards.Select(c => Card(c, "pick")).ToArray(), new { cause },
            minSelect, maxSelect, OwnerFor(cards));
        return Task.FromResult<IEnumerable<CardModel>>(picks.Select(i => cards[i]).ToArray());
    }

    public CardRewardSelection GetSelectedCardReward(IReadOnlyList<CardCreationResult> cards,
        IReadOnlyList<CardRewardAlternative> alternatives)
    {
        var choices = cards.Select(c => Card(c.Card, "take")).ToList();
        choices.AddRange(alternatives.Select(a => new Option("alternative", Label(a.Title))));
        var pick = Ask("reward", choices, null, 0, 1, OwnerFor(cards.Select(c => c.Card).ToArray()));
        if (pick.Length == 0) return default;
        int i = pick[0];
        return i < cards.Count ? new() { card = cards[i].Card } : new() { alternative = alternatives[i - cards.Count] };
    }
}
