// Read type signatures only. No game or Godot method bodies are needed.
// Generate empty managed shapes so the CLR can load models without a display.
using System.Reflection;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

var dir = Environment.GetEnvironmentVariable("STS2_DIR")
    ?? throw new InvalidOperationException("Set STS2_DIR to the game data folder.");
var api = Assembly.LoadFile(Path.Combine(dir, "GodotSharp.dll"));
using var pe = new PEReader(File.OpenRead(Path.Combine(dir, "sts2.dll")));
var metadata = pe.GetMetadataReader();
var types = new HashSet<Type>();
foreach (var handle in metadata.TypeReferences)
{
    var row = metadata.GetTypeReference(handle);
    var ns = metadata.GetString(row.Namespace);
    if (!ns.StartsWith("Godot", StringComparison.Ordinal)) continue;
    var type = api.GetType(ns + "." + metadata.GetString(row.Name), throwOnError: true);
    for (var t = type; t?.Assembly == api; t = t.BaseType) types.Add(t);
}

string Define(Type t)
{
    var name = t.Name.Split((char)96)[0];
    if (t.IsGenericType)
        name += "<" + string.Join(",", t.GetGenericArguments().Select(a => a.Name)) + ">";
    if (t.IsEnum) return $"public enum {name} {{}}";
    var kind = t.IsValueType ? "struct" : t.IsInterface ? "interface" : "class";
    var parent = t.BaseType == typeof(Attribute) ? " : System.Attribute" :
        t.BaseType?.Assembly == api ? " : global::" + t.BaseType.FullName!.Replace('+', '.') : "";
    var nested = t.GetNestedTypes().Where(n => !n.IsGenericType && (n.IsEnum || n.IsClass));
    return $"public partial {kind} {name}{parent} {{ {string.Join(" ", nested.Select(Define))} }}";
}

using var output = File.CreateText(args.Single());
output.WriteLine("#pragma warning disable CS0108");
output.WriteLine($"[assembly: System.Reflection.AssemblyVersion(\"{api.GetName().Version}\")]");
foreach (var type in types.OrderBy(t => t.FullName, StringComparer.Ordinal))
    output.WriteLine($"namespace {type.Namespace} {{ {Define(type)} }}");
