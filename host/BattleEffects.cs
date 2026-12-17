using System.Reflection;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Models.Monsters;
using MegaCrit.Sts2.Core.Nodes;

namespace SpirePilot;

/// <summary>
/// Crusher and Rocket require audio during BeforeDeath, even in test mode.
/// Limit the silent scene to the lethal hit. Leaving it active through victory
/// would ask the game to load graphical progression screens.
/// </summary>
internal sealed class BattleEffects : IDisposable
{
    private readonly HashSet<Creature> watched = [];
    private SilentScene? scene;

    public BattleEffects(IEnumerable<Creature> enemies)
    {
        foreach (var enemy in enemies)
        {
            // The Soul Nexus death animation assumes there is a Spine scene.
            // Detach that animation alone, leaving the other observers intact.
            if (enemy.Monster is SoulNexus nexus)
            {
                var animation = typeof(SoulNexus).GetMethod("AfterDeath", BindingFlags.Instance | BindingFlags.NonPublic);
                if (animation != null) enemy.Died -= animation.CreateDelegate<Action<Creature>>(nexus);
            }
            if (enemy.Monster is not (Crusher or Rocket)) continue;
            watched.Add(enemy);
            enemy.CurrentHpChanged += OnHealthChanged;
            enemy.Died += OnDeath;
        }
    }

    private void OnHealthChanged(int _, int __)
    {
        if (NGame.Instance != null || !watched.Any(c => c.CurrentHp <= 0)) return;
        scene = SilentScene.ForImpact();
    }

    private void OnDeath(Creature enemy)
    {
        watched.Remove(enemy);
        Unsubscribe(enemy);
        if (!watched.Any(c => c.CurrentHp <= 0)) ClearScene();
    }

    private void Unsubscribe(Creature enemy)
    {
        enemy.CurrentHpChanged -= OnHealthChanged;
        enemy.Died -= OnDeath;
    }

    private void ClearScene()
    {
        scene?.Dispose();
        scene = null;
    }

    public void Dispose()
    {
        foreach (var enemy in watched) Unsubscribe(enemy);
        ClearScene();
    }
}
