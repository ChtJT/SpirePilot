using MegaCrit.Sts2.Core.Entities.Merchant;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Runs;

namespace SpirePilot;

internal static class Store
{
    public static async Task Visit(Player player, Decisions ui)
    {
        var merchant = RunManager.Instance.MerchantSynchronizer;
        var rejected = new HashSet<MerchantEntry>();
        while (true)
        {
            var stock = merchant.GetInventoryFor(player);
            var entries = new List<MerchantEntry>();
            var actions = new List<Option>();
            foreach (var entry in stock.CharacterCardEntries.Cast<MerchantEntry>()
                         .Concat(stock.ColorlessCardEntries).Concat(stock.RelicEntries)
                         .Concat(stock.PotionEntries).Append(stock.CardRemovalEntry))
            {
                if (entry == null || !entry.IsStocked || entry.Cost > player.Gold || rejected.Contains(entry)) continue;
                var item = entry switch
                {
                    MerchantCardEntry card => Decisions.Card(card.CreationResult!.Card, "buyCard"),
                    MerchantPotionEntry potion when player.HasOpenPotionSlots &&
                        player.Relics.All(r => r.ShouldProcurePotion(potion.Model!, player)) => new Option("buyPotion",
                        Decisions.Label(potion.Model!.Title), Decisions.Label(potion.Model.DynamicDescription),
                        Key: potion.Model.Id.Entry),
                    MerchantRelicEntry relic => new Option("buyRelic",
                        Decisions.Label(relic.Model!.Title), Decisions.Label(relic.Model.DynamicDescription),
                        Key: relic.Model.Id.Entry),
                    MerchantCardRemovalEntry => new Option("remove", "Remove"),
                    _ => null
                };
                if (item == null) continue;
                entries.Add(entry);
                actions.Add(item with { Cost = entry.Cost, CardCost = item.Cost });
            }
            actions.Add(new("leave", "Leave"));
            var pick = ui.Ask("store", actions)[0];
            if (pick == entries.Count) return;
            if (!await entries[pick].OnTryPurchaseUnsynchronized(stock, false))
            {
                // A conditional veto is not a defeat. Leave inventory and gold
                // to the engine and remove that entry from subsequent offers.
                rejected.Add(entries[pick]);
                Console.Error.WriteLine($"Merchant declined {actions[pick].Op}.");
            }
        }
    }
}
