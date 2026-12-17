using System.Diagnostics;
using System.Text;
using System.Text.Json;
using SpireSearch;

Console.InputEncoding = Console.OutputEncoding = new UTF8Encoding(false);
var worker = new Planner();
var json = new JsonSerializerOptions { PropertyNameCaseInsensitive = true };
while (Console.ReadLine() is { } line)
{
    try
    {
        var task = JsonSerializer.Deserialize<Problem>(line, json)!;
        var watch = Stopwatch.StartNew();
        var result = worker.Run(task);
        Console.WriteLine(JsonSerializer.Serialize(new
        {
            kind = "search", elapsedMs = watch.Elapsed.TotalMilliseconds,
            visits = result.Visits, values = result.Means,
            nodes = result.Nodes, branches = result.Branches
        }));
    }
    catch (Exception e)
    {
        Console.WriteLine(JsonSerializer.Serialize(new { kind = "error", message = e.Message }));
    }
}
