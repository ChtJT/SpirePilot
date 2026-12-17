namespace Godot;

// Small value types used by game models even when no scene exists.
public partial class Mathf
{
    public static float DegToRad(float degrees) => degrees * (MathF.PI / 180);
    public static float Sin(float x) => MathF.Sin(x);
    public static float Cos(float x) => MathF.Cos(x);
    public static int Min(int a, int b) => Math.Min(a, b);
    public static int Max(int a, int b) => Math.Max(a, b);
    public static int Clamp(int n, int a, int b) => Math.Clamp(n, a, b);
    public static float Clamp(float n, float a, float b) => Math.Clamp(n, a, b);
    public static float Min(float a, float b) => Math.Min(a, b);
    public static float Max(float a, float b) => Math.Max(a, b);
    public static int CeilToInt(float n) => (int)MathF.Ceiling(n);
    public static int CeilToInt(double n) => (int)Math.Ceiling(n);
    public static int FloorToInt(float n) => (int)MathF.Floor(n);
    public static int RoundToInt(float n) => (int)MathF.Round(n);
    public static float Round(float n) => MathF.Round(n);
    public static float Log(float v) => MathF.Log(v);
    public static float Sqrt(float v) => MathF.Sqrt(v);
    public static float Pow(float v, float exp) => MathF.Pow(v, exp);
    public static float Abs(float v) => MathF.Abs(v);
    public static int Sign(float v) => MathF.Sign(v);
    public static float Lerp(float a, float b, float t) => a + (b - a) * t;
    public static double Lerp(double a, double b, double t) => a + (b - a) * t;
}

public partial struct Vector2(float x, float y)
{
    public float X = x, Y = y;
    public static Vector2 Zero => default;
    public static Vector2 One => new(1, 1);
    public static Vector2 Left => new(-1, 0);
    public static Vector2 Right => new(1, 0);
    public static Vector2 Up => new(0, -1);
    public static Vector2 Down => new(0, 1);
    public static Vector2 operator +(Vector2 a, Vector2 b) => new(a.X + b.X, a.Y + b.Y);
    public static Vector2 operator -(Vector2 a, Vector2 b) => new(a.X - b.X, a.Y - b.Y);
    public static Vector2 operator -(Vector2 v) => new(-v.X, -v.Y);
    public static Vector2 operator *(Vector2 v, float n) => new(v.X * n, v.Y * n);
    public static Vector2 operator *(float n, Vector2 v) => v * n;
    public static Vector2 operator /(Vector2 v, float n) => new(v.X / n, v.Y / n);
    public static Vector2 operator *(Vector2 v, Vector2 n) => new(v.X * n.X, v.Y * n.Y);
    public static Vector2 operator /(Vector2 v, Vector2 n) => new(v.X / n.X, v.Y / n.Y);
    public float LengthSquared() => X * X + Y * Y;
    public float Length() => MathF.Sqrt(LengthSquared());
    public Vector2 Normalized() => Length() == 0 ? default : this / Length();
    public Vector2 Rotated(float angle) => new(X * MathF.Cos(angle) - Y * MathF.Sin(angle), X * MathF.Sin(angle) + Y * MathF.Cos(angle));
    public static Vector2 FromAngle(float angle) => new(MathF.Cos(angle), MathF.Sin(angle));
    public Vector2 Lerp(Vector2 to, float by) => this + (to - this) * by;
    public float DistanceTo(Vector2 other) => (this - other).Length();
    public float DistanceSquaredTo(Vector2 other) => (this - other).LengthSquared();
}

public partial struct Vector2I(int x, int y)
{
    public int X = x, Y = y;
    public static Vector2I One => new(1, 1);
    public static Vector2I operator +(Vector2I a, Vector2I b) => new(a.X + b.X, a.Y + b.Y);
    public static Vector2I operator -(Vector2I a, Vector2I b) => new(a.X - b.X, a.Y - b.Y);
    public static Vector2I operator /(Vector2I a, int n) => new(a.X / n, a.Y / n);
}

public partial struct Vector3(float x, float y, float z)
{
    public float X = x, Y = y, Z = z;
}

public partial struct Rect2(Vector2 position, Vector2 size)
{
    public Rect2(float x, float y, float w, float h) : this(new(x, y), new(w, h)) { }
    public Vector2 Size { get; } = size;
    public Vector2 Position { get; } = position;
    public Vector2 End => Position + Size;
    public Vector2 GetCenter() => Position + Size * 0.5f;
}
