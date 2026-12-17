using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Localization;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Events;
using MegaCrit.Sts2.Core.Runs;

namespace SpirePilot;

/// <summary>Read individual event pages and hold a single ballot for shared events.</summary>
internal sealed class EventChoices(RunState run, Decisions ui)
{
    private static RunManager Game => RunManager.Instance;

    // The Trial's Double Down button opens the native abandon-run confirmation
    // dialog. It is neither a gameplay transition nor available in headless rooms.
    private static bool Offered(EventOption option) => !option.IsLocked &&
        option.TextKey != "TRIAL.pages.REJECT.options.DOUBLE_DOWN";

    private static Option Describe(EventModel ev, EventOption entry)
    {
        string Format(LocString? value)
        {
            if (value == null) return "";
            foreach (var (key, variable) in ev.DynamicVars)
                if (!value.Variables.ContainsKey(key)) value.Add(variable);
            return Decisions.Label(value);
        }
        return new("event", Format(entry.Title), Format(entry.Description), Key: entry.TextKey);
    }

    private static object Details(EventModel ev, object? vote = null) => new
    {
        name = Decisions.Label(ev.Title),
        key = ev.Id.Entry,
        text = Decisions.Label(ev.Description),
        vote
    };

    private int Ask(EventModel ev, EventOption[] options, object? vote = null)
    {
        ui.Focus(ev.Owner!);
        var choices = options.Select(entry => Describe(ev, entry)).ToArray();
        return ui.Ask("event", choices, Details(ev, vote))[0];
    }

    private async Task Resolve(EventModel ev, EventOption option)
    {
        ui.Focus(ev.Owner!);
        if (ev is CrystalSphere) await Divination.Play(ui, option);
        else await SilentScene.Choose(ev, option);
        await Game.EventSynchronizer.AwaitPendingOptionTasks();
    }

    private async Task Shared(EventModel[] team)
    {
        // Combat entry in particular waits for every player to take the same branch.
        // Build the ballot only from options all players can take.
        var keys = team[0].CurrentOptions.Where(Offered).Select(o => o.TextKey)
            .Where(key => team.All(e => e.CurrentOptions.Any(o => Offered(o) && o.TextKey == key))).ToArray();
        if (keys.Length == 0) throw new InvalidOperationException("No shared event choices.");
        var options = team.Select(e => keys.Select(k => e.CurrentOptions.First(o => o.TextKey == k)).ToArray()).ToArray();
        int leader = Math.Max(0, run.TotalFloor - 1) % team.Length;
        int count = keys.Length == 1 ? 1 : team.Length;
        var votes = new List<int>();
        for (int i = 0; i < count; i++)
        {
            int current = (leader + i) % team.Length;
            var vote = new { leader = team[leader].Owner!.NetId, number = i + 1, total = count };
            votes.Add(Ask(team[current], options[current], vote));
        }
        // GroupBy preserves the leader-first voting order for ties.
        int winner = votes.GroupBy(i => i).OrderByDescending(g => g.Count()).First().Key;
        for (int i = 0; i < team.Length; i++) await Resolve(team[i], options[i][winner]);
    }

    public async Task Visit()
    {
        var sync = Game.EventSynchronizer;
        var room = run.CurrentRoom;
        // Events changed its declared return type in 0.115. Query each seat
        // through the stable player API, preserving its order for ballots.
        var participants = run.Players.Select(sync.GetEventForPlayer).ToList();
        for (int page = 0; run.CurrentRoom == room; page++)
        {
            participants.RemoveAll(ev => ev.IsFinished || ev.Owner!.Creature.IsDead);
            if (participants.Count == 0) return;
            if (page > 32) throw new InvalidOperationException("Event did not advance.");
            foreach (var ev in participants)
            {
                ui.Focus(ev.Owner!);
                ev.CalculateVars();
            }
            if (sync.IsShared && participants.Count > 1)
            {
                await Shared(participants.ToArray());
                continue;
            }
            foreach (var ev in participants)
            {
                if (run.CurrentRoom != room) return;
                ui.Focus(ev.Owner!);
                var choices = ev.CurrentOptions.Where(Offered).ToArray();
                await Resolve(ev, choices[Ask(ev, choices)]);
            }
        }
    }
}
