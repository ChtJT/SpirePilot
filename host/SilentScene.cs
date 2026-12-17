using System.Reflection;
using MegaCrit.Sts2.Core.Audio.Debug;
using MegaCrit.Sts2.Core.Context;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Events;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.Audio;
using MegaCrit.Sts2.Core.Nodes.Vfx.Utilities;

namespace SpirePilot;

/// <summary>Provide only the effects a specific game callback requires, then restore the headless context.</summary>
internal sealed class SilentScene(Action restore) : IDisposable
{
    public void Dispose() => restore();

    public static SilentScene ForImpact()
    {
        const BindingFlags fields = BindingFlags.Instance | BindingFlags.NonPublic;
        var audio = new NAudioManager();
        typeof(NAudioManager).GetField("_audioNode", fields)!.SetValue(audio, new Godot.Node());
        var shake = new NScreenShake();
        shake._Ready();
        shake.SetMultiplier(0);
        var scene = new NGame();
        typeof(NGame).GetProperty(nameof(NGame.AudioManager))!.SetValue(scene, audio);
        typeof(NGame).GetField("_screenShake", fields)!.SetValue(scene, shake);
        typeof(NGame).GetProperty("HitStop", fields | BindingFlags.Public)!.SetValue(scene, new NHitStop());
        scene.SetScreenShakeTarget(new Godot.Control());
        typeof(NGame).GetProperty(nameof(NGame.RootSceneContainer))!.SetValue(scene, new NSceneContainer());
        var instance = typeof(NGame).GetProperty(nameof(NGame.Instance))!;
        instance.SetValue(null, scene);
        return new SilentScene(() => instance.SetValue(null, null));
    }

    public static async Task Choose(EventModel ev, EventOption option)
    {
        bool rest = ev is DenseVegetation && option.TextKey.EndsWith(".REST", StringComparison.Ordinal);
        bool nab = ev is PunchOff && option.TextKey.EndsWith(".NAB", StringComparison.Ordinal);
        using var effects = rest || nab || ev is Amalgamator ? ForImpact() : null;
        using var sound = rest || ev is JungleMazeAdventure ? SilentAudio() : null;
        // Entering the waterfall attempts to replace a local scene texture.
        // Apply this transition as an observer. The event still belongs to its owner.
        var previous = LocalContext.NetId;
        try
        {
            if (ev is Trial || ev is WaterfallOfObviousSecrets && option.TextKey.EndsWith(".ENTER", StringComparison.Ordinal))
                LocalContext.NetId = null;
            await option.Chosen();
        }
        finally { LocalContext.NetId = previous; }
    }

    private static SilentScene SilentAudio()
    {
        var field = typeof(NDebugAudioManager).GetField("_instance", BindingFlags.Static | BindingFlags.NonPublic)!;
        var previous = field.GetValue(null);
        field.SetValue(null, new NDebugAudioManager());
        return new SilentScene(() => field.SetValue(null, previous));
    }
}
