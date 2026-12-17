namespace Godot;

// Isolated services for the local adapter. The engine has no writable user directory.
public partial class OS
{
    public static string[] GetCmdlineArgs() => [];
    public static string[] GetCmdlineUserArgs() => [];
    public static bool HasFeature(string key) => false;
    public static bool IsDebugBuild() => false;
    public static string GetExecutablePath() => Environment.ProcessPath ?? "";
    public static string GetName() => OperatingSystem.IsWindows() ? "Windows" : "macOS";
    public static string GetUserDataDir() => "user://";
    public static string GetLocale() => "en_US";
}

public partial class Engine
{
    public static double TimeScale { get; set; } = 1;
    public static void SetTimeScale(double value) => TimeScale = value;
    public static bool IsEditorHint() => false;
    public static MainLoop GetMainLoop() => new SceneTree();
}

public partial class ProjectSettings
{
    public static string GlobalizePath(string path) => path;
}

public partial class GD
{
    private static volatile string? fault;
    public static void EnsureHealthy()
    {
        if (fault != null) throw new InvalidOperationException(fault);
    }
    public static void Print(string text)
    {
        if (text.Contains("[ERROR]") && text.Contains("Exception"))
            fault ??= text.Split('\n')[0];
        Console.Error.WriteLine(text);
    }
    public static void PrintErr(string text) => Print(text);
    public static void PrintRich(string text) => Print(text);
    public static void PushError(string text) => Print(text);
}

public partial class StringName(string name) : IDisposable
{
    public void Dispose() { }
    public override string ToString() => name;
    public static implicit operator StringName(string name) => new(name);
    public static implicit operator string(StringName value) => value.ToString();
}

public partial class StringExtensions
{
    public static string GetFile(string path) => Path.GetFileName(path);
    public static string GetBaseDir(string path) => Path.GetDirectoryName(path) ?? "";
    public static string PathJoin(string path, string file) => Path.Combine(path, file);
    public static string ToSnakeCase(string value) => System.Text.Json.JsonNamingPolicy.SnakeCaseLower.ConvertName(value);
}

public partial class DirAccess
{
    public static bool DirExistsAbsolute(string path) => true;
    public static Error MakeDirRecursiveAbsolute(string path) => default;
}

public partial class FileAccess
{
    public static bool FileExists(string path) => false;
    public static FileAccess? Open(string path, ModeFlags mode) => null;
    public static Error GetOpenError() => (Error)7;
    public string GetAsText(bool skipCr) => "";
    public void Close() { }
}

public partial class Time
{
    public static ulong GetTicksMsec() => (ulong)Environment.TickCount64;
}

public partial class AudioStreamPlayer
{
    public AudioStream? Stream { get; set; }
    public float VolumeLinear { get; set; }
    public float PitchScale { get; set; }
    public StringName Bus { get; set; } = "Master";
    public new partial class SignalName { public static readonly StringName Finished = "finished"; }
    public void Play(float offset) { }
    public bool IsPlaying() => false;
    public void Stop() { }
}
