using System.Runtime.Loader;
using System.Text;
using System.Text.Json;
using SpirePilot;

Console.InputEncoding = Console.OutputEncoding = new UTF8Encoding(false);
var protocol = Console.Out;
Console.SetOut(Console.Error);
try
{
    var root = Environment.GetEnvironmentVariable("STS2_DIR")!;
    AssemblyLoadContext.Default.Resolving += (context, name) =>
    {
        // Never fall back to native Godot bindings in this process.
        if (name.Name is null or "GodotSharp") return null;
        var path = Path.Combine(root, name.Name + ".dll");
        return File.Exists(path) ? context.LoadFromAssemblyPath(path) : null;
    };
    if (args.Length != 5) throw new ArgumentException("Expected seed, hero, ascension, language, pack.");
    await Session.Play(protocol, args[0], args[1], int.Parse(args[2]), args[3], args[4]);
    return 0;
}
catch (Exception error)
{
    Console.Error.WriteLine(error);
    protocol.WriteLine(JsonSerializer.Serialize(new { kind = "error", message = error.GetBaseException().Message }));
    return 1;
}
