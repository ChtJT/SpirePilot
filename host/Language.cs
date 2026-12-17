using System.Reflection;
using System.Text;
using System.Text.Json;
using MegaCrit.Sts2.Core.Localization;

namespace SpirePilot;

// Resolve UI strings from the installed game. No asset files are exported.
internal static class Language
{
    const BindingFlags Private = BindingFlags.NonPublic | BindingFlags.Instance;

    public static void Load(string package, string locale)
    {
        var english = new Dictionary<string, LocTable>();
        var localized = new Dictionary<string, LocTable>();
        using var file = File.OpenRead(package);
        using var reader = new BinaryReader(file);
        if (reader.ReadUInt32() != 0x43504447 || reader.ReadUInt32() != 3)
            throw new InvalidDataException("Expected a Godot 3-format resource pack.");
        file.Position = 20;
        if ((reader.ReadUInt32() & 1) != 0) throw new InvalidDataException("Encrypted index not supported.");
        var origin = reader.ReadInt64();
        file.Position = reader.ReadInt64();
        var count = reader.ReadInt32();
        for (int i = 0; i < count; i++)
        {
            var length = reader.ReadInt32();
            if (length is < 1 or > 4096) throw new InvalidDataException("Invalid index.");
            var name = Encoding.UTF8.GetString(reader.ReadBytes(length)).TrimEnd('\0');
            var offset = reader.ReadInt64();
            var size = reader.ReadInt64();
            file.Position += 20;
            if (!name.EndsWith(".json") || !name.StartsWith("localization/")) continue;
            var parts = name.Split('/');
            if (parts.Length != 3 || (parts[1] != "eng" && parts[1] != locale)) continue;
            if (size is < 0 or > 16_000_000) throw new InvalidDataException(name);
            var next = file.Position;
            file.Position = checked(origin + offset);
            var dict = JsonSerializer.Deserialize<Dictionary<string, string>>(reader.ReadBytes((int)size))!;
            var key = Path.GetFileNameWithoutExtension(name);
            var tables = parts[1] == "eng" ? english : localized;
            tables[key] = new LocTable(key, dict, english.GetValueOrDefault(key));
            file.Position = next;
        }
        if (!english.ContainsKey("cards")) throw new InvalidDataException("Game text missing.");
        foreach (var (k, v) in english) localized.TryAdd(k, v);
        var manager = (LocManager)System.Runtime.CompilerServices.RuntimeHelpers.GetUninitializedObject(typeof(LocManager));
        var type = typeof(LocManager);
        type.GetProperty("Instance")!.SetValue(null, manager);
        type.GetField("_tables", Private)!.SetValue(manager, localized);
        type.GetField("_engTables", Private)!.SetValue(manager, english);
        type.GetProperty("Language")!.SetValue(manager, locale);
        type.GetProperty("CultureInfo")!.SetValue(manager, System.Globalization.CultureInfo.InvariantCulture);
        type.GetMethod("LoadLocFormatters", Private)!.Invoke(manager, null);
    }
}
