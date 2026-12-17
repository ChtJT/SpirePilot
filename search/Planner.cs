using System.Runtime.CompilerServices;

namespace SpireSearch;

// Numeric, observable summaries only. No dependency on the adapter or game.
internal sealed record Problem(int Simulations, uint Stream, int Depth, int Hp, int Block,
    int Energy, int Stars, int Team, Enemy[] Enemies, Move[] Moves, Move[] Bag,
    int Remaining, Move[] Recycle, int Arrows, int ArrowSlots, int PetHp);
internal sealed record Enemy(int Hp, int Block, int Intent, int[] History, int Doom);
internal readonly record struct Move(int Slot, int Target, int Kind, int Cost, int Stars,
    int Damage, int Guard, int Draw, int Gain, int Weak, int Vulnerable, int Strength,
    int Reduce, float Utility, float Prior, int Symbol, int GainStars, int Arrow,
    int Summon, int NextBlock, int Doom);

internal sealed class Planner
{
    private struct Node
    {
        public int First, Count, Visits;
        public float Sum;
    }

    private struct Edge
    {
        public int Action, Visits;
        public float Prior, Sum;
    }

    private Node[] nodes = new Node[2048];
    private Edge[] edges = new Edge[16384];
    // Only the action edge and newly revealed observation index successors.
    // Nothing about future samples is used for selection or transpositions.
    private readonly Dictionary<(int Edge, ulong Observation), int> children = new(2048);
    private readonly World world = new();
    private int nodeCount, edgeCount, branches;
    private const int EdgeLimit = 1 << 20;

    public (int[] Visits, float[] Means, int Nodes, int Branches) Run(Problem task)
    {
        if (task.Simulations is < 1 or > 65536 || task.Depth is < 2 or > 16 ||
            task.Moves.Length is < 2 or > 256 || task.Enemies.Length is < 1 or > 16 ||
            task.Moves.Any(x => x.Slot is < 0 or > 62 || x.Target >= task.Enemies.Length) ||
            task.Bag.Length + task.Recycle.Length > 1024)
            throw new ArgumentException("Unsupported search dimensions.");
        if (nodes.Length < task.Simulations + 1) Array.Resize(ref nodes, task.Simulations+1);
        children.Clear();
        nodeCount = edgeCount = branches = 0;
        world.Setup(task);
        Expand(true);
        Span<int> path = stackalloc int[16];
        Span<int> visited = stackalloc int[16];
        for (int simulation = 0; simulation < task.Simulations; simulation++)
        {
            world.Reset();
            int node = 0, length = 0;
            bool rollout = false;
            while (!world.Finished)
            {
                if (rollout)
                {
                    world.Apply(world.Rollout());
                    continue;
                }
                int idx = Select(node);
                visited[length] = node;
                path[length++] = idx;
                ulong observation = world.Apply(edges[idx].Action);
                if (world.Finished) break;
                if (!children.TryGetValue((idx, observation), out var next))
                {
                    // Expand at most one node each simulation; finish by rollout.
                    if (edgeCount + world.Count <= EdgeLimit)
                    {
                        children.Add((idx, observation), Expand(false));
                        if (observation != 0) branches++;
                    }
                    rollout = true;
                }
                else node = next;
            }
            float value = world.Return;
            for (int i = 0; i < length; i++)
            {
                ref Edge e = ref edges[path[i]];
                e.Visits++;
                e.Sum += value;
                ref Node n = ref nodes[visited[i]];
                n.Visits++;
                n.Sum += value;
            }
        }
        int count = task.Moves.Length;
        var visits = new int[count];
        var means = new float[count];
        for (int i = 0; i < count; i++)
        {
            ref Edge edge = ref edges[i];
            visits[i] = edge.Visits;
            means[i] = edge.Sum / Math.Max(1, edge.Visits);
        }
        return (visits, means, nodeCount, branches);
    }

    private int Expand(bool root)
    {
        if (edges.Length < edgeCount + world.Count)
            Array.Resize(ref edges, Math.Min(EdgeLimit, edges.Length*2));
        int start = edgeCount;
        float total = 0;
        for (int i = 0; i < world.Count; i++)
        {
            if (!root && !world.Legal(i)) continue;
            float weight = root ? world.Prior(i) : world.Heuristic(i);
            edges[edgeCount++] = new Edge { Action = i, Prior = weight };
            total += weight;
        }
        if (edgeCount == start) throw new InvalidOperationException("Missing end action.");
        // A small uniform component makes a low policy logit recoverable.
        float floor = .18f / (edgeCount-start), scale = .82f / Math.Max(1e-8f, total);
        for (int i = start; i < edgeCount; i++) edges[i].Prior = floor + edges[i].Prior*scale;
        nodes[nodeCount] = new Node { First = start, Count = edgeCount-start };
        return nodeCount++;
    }

    [MethodImpl(MethodImplOptions.AggressiveInlining)]
    private int Select(int index)
    {
        ref var node = ref nodes[index];
        int best = node.First;
        if (index == 0 && node.Visits < node.Count) return node.Visits;
        float peak = float.MinValue;
        float bonus = 1.18f*MathF.Sqrt(1+node.Visits);
        float parent = node.Sum/Math.Max(1,node.Visits);
        for (int i = node.First; i < node.First+node.Count; i++)
        {
            ref var edge = ref edges[i];
            float q = edge.Visits == 0 ? parent : edge.Sum/edge.Visits;
            float u = q + bonus*edge.Prior/(1+edge.Visits);
            if (u > peak) { best = i; peak = u; }
        }
        return best;
    }
}
