using System.Reflection;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Events.Custom.CrystalSphereEvent;
using MegaCrit.Sts2.Core.Events.Custom.CrystalSphereEvent.CrystalSphereItems;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.CommonUi;
using MegaCrit.Sts2.Core.Nodes.Events.Custom.CrystalSphere;
using MegaCrit.Sts2.Core.Nodes.Screens.Overlays;
using Tool = MegaCrit.Sts2.Core.Events.Custom.CrystalSphereEvent.CrystalSphereMinigame.CrystalSphereToolType;

namespace SpirePilot;

/// <summary>Expose the installed game's divination model as a set of visible cells and legal moves.</summary>
internal static class Divination
{
    private const BindingFlags Private = BindingFlags.NonPublic | BindingFlags.Instance;

    private static NCrystalSphereScreen SetupOverlay()
    {
        var root = NGame.Instance!.RootSceneContainer;
        var world = new NRun();
        var visuals = new NGlobalUi();
        var overlay = new NOverlayStack();
        typeof(NOverlayStack).GetField("_backstop", Private)!.SetValue(overlay, new Godot.Control());
        typeof(NGlobalUi).GetProperty(nameof(NGlobalUi.Overlays))!.SetValue(visuals, overlay);
        typeof(NRun).GetProperty(nameof(NRun.GlobalUi))!.SetValue(world, visuals);
        typeof(NSceneContainer).GetProperty(nameof(NSceneContainer.CurrentScene))!.SetValue(root, world);
        var screen = new NCrystalSphereScreen();
        typeof(NCrystalSphereScreen).GetField("_itemsContainer", Private)!.SetValue(screen, new Godot.Control());
        return screen;
    }

    // The event first collects payment, which can trigger relics. Only create
    // an overlay when the game requests its actual screen, after payment.
    private static async Task<(Task result, CrystalSphereMinigame? grid)> Open(EventOption option)
    {
        SilentScene? scene = null;
        NCrystalSphereScreen? screen = null;
        Godot.PackedScene.Prepare = type =>
        {
            if (type != typeof(NCrystalSphereScreen) || screen != null)
                throw new NotSupportedException($"Unexpected scene during divination: {type.Name}.");
            scene = SilentScene.ForImpact();
            return screen = SetupOverlay();
        };
        try
        {
            var entity = typeof(NCrystalSphereScreen).GetField("_entity", Private)!;
            var result = option.Chosen();
            while (!result.IsCompleted)
            {
                if (screen != null && entity.GetValue(screen) is CrystalSphereMinigame grid)
                    return (result, grid);
                await Task.Delay(2);
            }
            return (result, null);
        }
        finally
        {
            Godot.PackedScene.Prepare = null;
            scene?.Dispose();
        }
    }

    private static char Visible(CrystalSphereCell cell) => cell.IsHidden ? '?' : cell.Item switch
    {
        CrystalSphereCardReward => 'C',
        CrystalSphereRelic => 'R',
        CrystalSpherePotion => 'P',
        CrystalSphereGold => 'G',
        CrystalSphereCurse => 'X',
        _ => '.'
    };

    public static async Task Play(Decisions ui, EventOption option)
    {
        var (result, grid) = await Open(option);
        if (grid != null)
        {
            int width = grid.GridSize.X;
            var cells = grid.cells.Cast<CrystalSphereCell>().OrderBy(c => c.Y).ThenBy(c => c.X).ToArray();
            while (!grid.IsFinished && grid.DivinationCount > 0 && !result.IsCompleted)
            {
                var actions = new List<(Tool Tool, CrystalSphereCell Cell)>();
                var options = new List<Option>();
                foreach (var tool in new[] { Tool.Big, Tool.Small })
                {
                    grid.SetTool(tool);
                    foreach (var cell in cells.Where(c => c.IsHidden))
                    {
                        grid.SetHoveredCell(cell);
                        var area = cells.Where(c => c.IsHidden && c.IsHighlighted)
                            .Select(c => c.Y * width + c.X).ToArray();
                        grid.UnsetHoveredCell();
                        actions.Add((tool, cell));
                        options.Add(new("reveal", $"{(char)('A' + cell.X)}{cell.Y + 1}", Key: tool.ToString(), Area: area));
                    }
                }
                if (actions.Count == 0) throw new InvalidOperationException("No fog left to reveal.");
                var detail = new { width, cells = new string(cells.Select(Visible).ToArray()), remaining = grid.DivinationCount };
                var (toolChoice, target) = actions[ui.Ask("sphere", options, detail)[0]];
                grid.SetTool(toolChoice);
                grid.SetHoveredCell(target);
                await grid.CellClicked(target);
                grid.UnsetHoveredCell();
            }
        }
        await result;
    }
}
