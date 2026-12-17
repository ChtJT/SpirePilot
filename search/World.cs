using System.Runtime.CompilerServices;

namespace SpireSearch;

/// <summary>
/// A two-turn stochastic scoring model, not an engine replica. All hidden draws
/// and subsequent intents are sampled lazily from public-history estimates.
/// Reusable buffers keep the simulation loop free of per-state heap allocations.
/// </summary>
internal sealed class World
{
    private struct Foe
    {
        public int Hp, Block, Intent, Weak, Vulnerable, Doom;
    }

    private Problem p = null!;
    private readonly Foe[] foes = new Foe[16];
    private readonly Move[] moves = new Move[768];
    private readonly int[] bag = new int[1024];
    private uint stream;
    private int usedDraws, bagLeft, recycleLeft, startingSlot, nextSlot, alive;
    private int hp, guard, energy, stars, strength, turn, step, incoming;
    private int arrows, pet, nextBlock;
    private float score, discount;
    private ulong used;
    public bool Finished { get; private set; }
    public int Count { get; private set; }
    public float Return => Math.Clamp(score*.05f, -4f, 4f);

    public void Setup(Problem task)
    {
        p = task;
        stream = p.Stream == 0 ? 0x9e3779b9u : p.Stream;
        startingSlot = p.Moves.Max(a => a.Slot) + 1;
        Reset();
    }

    public void Reset()
    {
        Count = p.Moves.Length;
        p.Moves.AsSpan().CopyTo(moves);
        nextSlot = startingSlot;
        hp = p.Hp;
        guard = p.Block;
        energy = p.Energy;
        stars = p.Stars;
        arrows = p.Arrows;
        pet = p.PetHp;
        nextBlock = 0;
        discount = 1;
        score = 0;
        used = 0;
        step = turn = strength = usedDraws = incoming = 0;
        Finished = false;
        alive = p.Enemies.Length;
        for (int j = 0; j < alive; j++)
        {
            var e = p.Enemies[j];
            foes[j] = new Foe { Hp = e.Hp, Block = e.Block, Intent = e.Intent, Doom = e.Doom };
            incoming += e.Intent;
        }
        bagLeft = p.Bag.Length;
        recycleLeft = p.Recycle.Length;
        for (int i = 0; i < bagLeft; i++) bag[i] = i;
        for (int i = 0; i < recycleLeft; i++) bag[bagLeft+i] = i;
    }

    [MethodImpl(MethodImplOptions.AggressiveInlining)]
    private int Next(int n)
    {
        stream ^= stream << 13;
        stream ^= stream >> 17;
        stream ^= stream << 5;
        return (int)(((ulong)stream*(uint)n) >> 32);
    }

    public float Prior(int i) => moves[i].Prior;

    [MethodImpl(MethodImplOptions.AggressiveInlining)]
    public bool Legal(int i)
    {
        ref readonly Move move = ref moves[i];
        return move.Kind == 2 || (move.Cost <= energy && move.Stars <= stars && move.Arrow<=arrows &&
            (used & (1UL << move.Slot)) == 0 && (move.Target < 0 || foes[move.Target].Hp > 0));
    }

    private int Threat(in Foe foe) => foe.Hp <= 0 ? 0 : foe.Weak > 0 ? foe.Intent*3/4 : foe.Intent;

    public float Heuristic(int i)
    {
        ref readonly var a = ref moves[i];
        if (a.Kind == 2) return .8f;
        int useful = Math.Min(Math.Max(0, incoming-guard-pet), a.Guard+a.Summon);
        float value = useful*1.4f + (a.Damage+a.Doom)*.65f + a.Draw*2 + a.Utility + a.Gain*4;
        if (a.Target >= 0)
        {
            ref var e = ref foes[a.Target];
            if (e.Hp+e.Block <= a.Damage+strength) value += 13+Threat(e);
            if (a.Weak > 0 || a.Reduce > 0) value += Threat(e)*.35f;
            if (a.Vulnerable > 0 && energy > a.Cost) value += 3;
        }
        else if (a.Damage > 0) value += a.Damage*.5f*(alive-1);
        return Math.Max(.08f, value/Math.Max(1, a.Cost));
    }

    public int Rollout()
    {
        int best = -1;
        float peak = -1;
        for (int i = 0; i < Count; i++)
        {
            if (!Legal(i)) continue;
            float weight = Heuristic(i) * (1 + Next(32)*.01f);
            if (weight > peak) { best = i; peak = weight; }
        }
        return best;
    }

    private void Hit(int i, in Move a)
    {
        ref var enemy = ref foes[i];
        if (enemy.Hp <= 0) return;
        incoming -= Threat(enemy);
        int amount = a.Damage > 0 ? Math.Max(0, a.Damage + strength) : 0;
        if (enemy.Vulnerable > 0) amount += amount/2;
        int blocked = Math.Min(amount, enemy.Block);
        enemy.Block -= blocked;
        int dealt = Math.Min(enemy.Hp, amount - blocked);
        enemy.Hp -= dealt;
        // Some scripted phases display a sentinel HP bar. Surviving the
        // incoming move matters more there than removing a few virtual HP.
        if (enemy.Hp < 1_000_000)
            score += discount*(dealt*.78f + blocked*.32f + Math.Min(a.Doom, Math.Max(0,enemy.Hp-enemy.Doom))*.58f);
        enemy.Doom += a.Doom;
        if (enemy.Hp == 0)
        {
            alive--;
            score += discount*4;
        }
        else
        {
            enemy.Weak += a.Weak;
            enemy.Vulnerable += a.Vulnerable;
            enemy.Intent = Math.Max(0, enemy.Intent-a.Reduce);
            incoming += Threat(enemy);
        }
    }

    [MethodImpl(MethodImplOptions.AggressiveInlining)]
    private static ulong Reveal(ulong observation, int value) =>
        unchecked((observation ^ ((uint)value+1UL))*1099511628211UL);

    // An exchangeable draw, without replacement. A new observation branch is
    // made only AFTER the card becomes visible, never for unseen deck order.
    private ulong Draw(int count, ulong observation)
    {
        for (int i = 0; i < count && nextSlot < 63 && Count+alive <= moves.Length; i++)
        {
            Move card;
            if (bagLeft > 0 && usedDraws < p.Remaining)
            {
                int j = Next(bagLeft);
                card = p.Bag[bag[j]];
                bag[j] = bag[--bagLeft];
                usedDraws++;
            }
            else if (recycleLeft > 0)
            {
                int j = p.Bag.Length+Next(recycleLeft);
                card = p.Recycle[bag[j]];
                bag[j] = bag[p.Bag.Length + --recycleLeft];
            }
            else break;
            observation = Reveal(observation, card.Symbol);
            int slot = nextSlot++;
            if (card.Target == -2)
            {
                for (int j = 0; j < p.Enemies.Length; j++)
                    if (foes[j].Hp > 0) moves[Count++] = card with { Slot = slot, Target = j };
            }
            else moves[Count++] = card with { Slot = slot };
        }
        return observation;
    }

    private void Settle()
    {
        int taken = Math.Max(0, incoming-guard);
        int absorbed = Math.Min(pet, taken);
        pet -= absorbed;
        int lost = taken-absorbed;
        score -= discount*.18f*absorbed;
        hp -= lost;
        score -= discount*lost*(hp < 15 ? 2.15f : 1.32f);
        if (hp <= 0) score -= 55;
    }

    private ulong EndTurn()
    {
        Settle();
        if (turn > 0 || hp <= 0 || step >= p.Depth)
        {
            Finished = true;
            return 0;
        }
        turn++;
        discount = .58f;
        ulong observation = 14695981039346656037UL;
        incoming = 0;
        for (int i = 0; i < p.Enemies.Length; i++)
        {
            ref var enemy = ref foes[i];
            if (enemy.Hp <= 0) continue;
            enemy.Weak = Math.Max(0, enemy.Weak-1);
            enemy.Vulnerable = Math.Max(0, enemy.Vulnerable-1);
            enemy.Block = 0;
            int[] history = p.Enemies[i].History;
            // Smooth a sparse empirical distribution with a neutral prior.
            int k = Next(history.Length+3);
            enemy.Intent = k < history.Length ? history[k] : (k-history.Length)*6;
            incoming += Threat(enemy);
            observation = Reveal(observation, enemy.Intent);
        }
        guard = nextBlock;
        nextBlock = 0;
        arrows = p.ArrowSlots;
        energy = 3;
        used = 0;
        nextSlot = 1;
        moves[0] = new Move { Kind = 2, Target = -1 };
        Count = 1;
        return Draw(5, observation);
    }

    public ulong Apply(int index)
    {
        step++;
        ref readonly var a = ref moves[index];
        if (a.Kind == 2) return EndTurn();
        used |= 1UL << a.Slot;
        energy += a.Gain-a.Cost;
        stars += a.GainStars-a.Stars;
        arrows -= a.Arrow;
        pet += a.Summon;
        nextBlock += a.NextBlock;
        guard += a.Guard;
        score += discount*a.Utility;
        if (a.Target >= 0) Hit(a.Target, a);
        else if (a.Damage > 0 || a.Weak > 0 || a.Reduce > 0 || a.Vulnerable > 0 || a.Doom > 0)
            for (int i = 0; i < p.Enemies.Length; i++) Hit(i, a);
        strength += a.Strength;
        if (alive == 0)
        {
            score += 11*discount;
            Finished = true;
        }
        else if (step == p.Depth)
        {
            Settle();
            Finished = true;
        }
        else if (a.Draw > 0) return Draw(a.Draw, 0);
        return 0;
    }
}
