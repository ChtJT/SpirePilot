namespace Godot;

// No scene or renderer is created. Rendering-only operations have no visible effects.
public partial struct Color
{
    public float R, G, B, A;
    public Color(string text) { }
    public Color(float r, float g, float b, float a) => (R, G, B, A) = (r, g, b, a);
    public Color(Color color, float a) : this(color.R, color.G, color.B, a) { }
    public static Color FromHtml(ReadOnlySpan<char> text) => default;
}

public partial class Colors
{
    public static Color Transparent => default;
    public static Color Black => default;
    public static Color DarkRed => default;
    public static Color White => default;
    public static Color Magenta => default;
    public static Color Green => default;
    public static Color Red => default;
    public static Color DarkGray => default;
    public static Color Gray => default;
    public static Color DimGray => default;
    public static Color Cyan => default;
    public static Color Blue => default;
    public static Color Purple => default;
}

public partial class Control
{
    public MouseFilterEnum MouseFilter { get; set; }
    public Vector2 GlobalPosition { get; set; }
    public Vector2 Position { get; set; }
    public Vector2 Size { get; set; }
    public Vector2 Scale { get; set; }
}

public partial class Node
{
    public Tween CreateTween() => new();
    public SceneTree GetTree() => new();
    public bool IsInsideTree() => false;
    public bool IsNodeReady() => true;
    public void QueueFree() { }
    public double GetProcessDeltaTime() => 1.0 / 60;
    public StringName Name { get; set; } = "";
    public void AddChild(Node child, bool readable, InternalMode mode) { }
    public void RemoveChild(Node child) { }
    public bool IsAncestorOf(Node child) => false;
    public int GetIndex(bool internalNodes) => 0;
    public int GetChildCount(bool internalNodes) => 0;
    public Collections.Array<Node> GetChildren(bool internalNodes) => new();
    public Node? GetParent() => null;
    public T? GetParent<T>() => default;
    public T? GetChild<T>(int index, bool includeInternal) => default;
    public Node? GetChild(int index, bool includeInternal) => null;
    public T? GetNode<T>(NodePath path) => default;
    public T? GetNodeOrNull<T>(NodePath path) => default;
    public Node? GetNode(NodePath path) => null;
    public void Reparent(Node parent, bool keepGlobal) { }
    public void MoveChild(Node child, int index) { }
    public new partial class MethodName
    {
        public static readonly StringName AddChild = "add_child";
        public static readonly StringName MoveChild = "move_child";
    }
}

public partial class Node2D
{
    public Vector2 Position { get; set; }
    public Vector2 GlobalPosition { get; set; }
    public Vector2 Scale { get; set; }
    public float RotationDegrees { get; set; }
}

public partial class Sprite2D
{
    public Texture2D? Texture { get; set; }
    public Vector2 Offset { get; set; }
    public bool Centered { get; set; }
}

public partial class CanvasItem
{
    public void SetVisible(bool value) => Visible = value;
    public void SetModulate(Color color) => Modulate = color;
    public void SetSelfModulate(Color color) => SelfModulate = color;
    public void Show() => Visible = true;
    public void Hide() => Visible = false;
    public void MoveToFront() { }
    public int ZIndex { get; set; }
    public Material? Material { get; set; }
    public bool Visible { get; set; }
    public Color Modulate { get; set; }
    public Color SelfModulate { get; set; }
    public Rect2 GetViewportRect() => new(0, 0, 1920, 1080);
}

public partial class NodePath
{
    public NodePath(string value) { }
    public static implicit operator NodePath(string value) => new(value);
}

public partial class GpuParticles2D
{
    public Material ProcessMaterial { get; set; } = new ParticleProcessMaterial();
    public bool Emitting { get; set; }
    public int Amount { get; set; }
    public void Restart() { }
}

public partial class ParticleProcessMaterial
{
    public Color Color { get; set; }
    public Vector3 EmissionBoxExtents { get; set; }
}

public partial class PackedScene
{
    // The host can lend a prepared, managed node for a single scene request.
    // Arbitrary resource paths never instantiate types.
    public static Func<Type, Node>? Prepare { get; set; }

    public T Instantiate<T>(GenEditState mode) => Prepare?.Invoke(typeof(T)) is T node
        ? node : throw new NotSupportedException($"No headless view for {typeof(T).Name}.");
}

public partial class ResourceLoader
{
    public static bool Exists(string path, string hint) => false;
    public static T Load<T>(string path, string hint, CacheMode mode)
    {
        // The asset cache requests Resource and casts according to the original path.
        object resource = Path.GetExtension(path).ToLowerInvariant() switch
        {
            ".wav" or ".mp3" or ".ogg" => new AudioStream(),
            ".tres" when path.StartsWith("res://debug_audio/", StringComparison.Ordinal) => new AudioStream(),
            ".tscn" or ".scn" => new PackedScene(),
            _ => new CompressedTexture2D()
        };
        return resource is T typed ? typed : Activator.CreateInstance<T>();
    }
}

public partial class FastNoiseLite
{
    public float Frequency { get; set; }
    public int Seed { get; set; }
    public int FractalOctaves { get; set; }
    public float FractalGain { get; set; }
    public NoiseTypeEnum NoiseType { get; set; }
}
