// The independent judge of scripts/ci_public_projects.py. Reads each model folder named on standard input with
// Microsoft's own library and writes it back as JSON, one line per model. With --schema it writes the schema of that
// JSON instead, which names everything the format can hold. Used only in CI, never shipped.
using Tom = Microsoft.AnalysisServices.Tabular;

if (args.Contains("--schema"))
{
    Console.WriteLine(Tom.JsonSerializer.GenerateSchema<Tom.Model>());
    return;
}
var options = new Tom.SerializeOptions
{
    IgnoreInferredObjects = true,
    IgnoreInferredProperties = true,
    IgnoreTimestamps = true,
};
while (Console.ReadLine() is { } folder)
{
    string? model = null, error = null, message = null;
    try
    {
        var definition = Path.Combine(folder, "definition");
        var database = Directory.Exists(definition)
            ? Tom.TmdlSerializer.DeserializeDatabaseFromFolder(definition)
            : Tom.JsonSerializer.DeserializeDatabase(
                File.ReadAllText(Path.Combine(folder, "model.bim")), null,
                Microsoft.AnalysisServices.CompatibilityMode.PowerBI);
        model = Tom.JsonSerializer.SerializeDatabase(database, options);
    }
    catch (Exception problem)
    {
        error = problem.GetType().Name;
        message = problem.Message;  // may quote the model: printed for the invented project only
    }
    Console.WriteLine(System.Text.Json.JsonSerializer.Serialize(new { folder, model, error, message }));
}
