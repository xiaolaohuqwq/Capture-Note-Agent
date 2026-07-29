namespace CaptureNote.Host.Worker;

public sealed record WorkerClientOptions(
    string FileName,
    IReadOnlyList<string> Arguments,
    string WorkingDirectory,
    TimeSpan StartupTimeout,
    IReadOnlyDictionary<string, string>? EnvironmentVariables = null)
{
    public static WorkerClientOptions Development(
        string repositoryRoot,
        string? testDataDirectory = null) => new(
        "uv",
        ["run", "--project", Path.Combine(repositoryRoot, "worker"), "capturenote-worker"],
        repositoryRoot,
        TimeSpan.FromSeconds(10),
        testDataDirectory is null
            ? null
            : new Dictionary<string, string>
            {
                ["CAPTURENOTE_TEST_DATA_DIR"] = testDataDirectory,
            });

    public static WorkerClientOptions Packaged(string executablePath) => new(
        executablePath,
        [],
        Path.GetDirectoryName(executablePath)
            ?? throw new ArgumentException("Worker executable has no parent directory."),
        TimeSpan.FromSeconds(15));
}
