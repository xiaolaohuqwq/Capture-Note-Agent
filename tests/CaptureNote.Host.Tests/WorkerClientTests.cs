using CaptureNote.Host.Protocol;
using CaptureNote.Host.Worker;

namespace CaptureNote.Host.Tests;

public sealed class WorkerClientTests
{
    [Fact]
    public async Task StartsRealWorkerAndPingsOverUtf8Jsonl()
    {
        await using var client = new JsonlWorkerClient(
            CreateTestOptions());

        await client.StartAsync(CancellationToken.None);

        Assert.Equal("pong", await client.PingAsync(CancellationToken.None));
    }

    [Fact]
    public async Task PrepareCapturePreservesTimestampAndUnicodePath()
    {
        var root = Path.Combine(
            Path.GetTempPath(),
            "CaptureNoteTests",
            Guid.NewGuid().ToString("N"),
            "中文 notes");
        await using var client = new JsonlWorkerClient(
            CreateTestOptions());
        await client.StartAsync(CancellationToken.None);
        var capturedAt = new DateTimeOffset(2026, 7, 30, 23, 59, 59, TimeSpan.FromHours(8));

        var result = await client.PrepareCaptureAsync(
            new PrepareCaptureRequest(root, capturedAt, "PP-OCRv6", "deepseek-chat"),
            CancellationToken.None);

        Assert.StartsWith(root, result.ScreenshotPath, StringComparison.OrdinalIgnoreCase);
        Assert.Equal("2026-07-30.md", Path.GetFileName(result.NotePath));
        Assert.StartsWith("images/", result.ScreenshotFile, StringComparison.Ordinal);
    }

    [Fact]
    public async Task StructuredWorkerErrorsDoNotExposePayloads()
    {
        await using var client = new JsonlWorkerClient(
            CreateTestOptions());
        await client.StartAsync(CancellationToken.None);

        var exception = await Assert.ThrowsAsync<WorkerOperationException>(
            () => client.RequestAsync<object>(
                "method-does-not-exist",
                new { private_text = "must-not-appear" },
                CancellationToken.None));

        Assert.Equal("validation_error", exception.Code);
        Assert.DoesNotContain("must-not-appear", exception.Message, StringComparison.Ordinal);
    }

    [Fact]
    public async Task UnexpectedWorkerExitHasStructuredErrorCode()
    {
        var repositoryRoot = FindRepositoryRoot();
        var script = Path.Combine(
            repositoryRoot,
            "tests",
            "CaptureNote.Host.Tests",
            "Fixtures",
            "exit-after-ping.ps1");
        await using var client = new JsonlWorkerClient(
            new WorkerClientOptions(
                "powershell",
                ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
                repositoryRoot,
                TimeSpan.FromSeconds(5)));
        await client.StartAsync(CancellationToken.None);
        await Task.Delay(500, CancellationToken.None);

        var exception = await Assert.ThrowsAsync<WorkerOperationException>(
            () => client.PingAsync(CancellationToken.None));

        Assert.Equal("worker_exit", exception.Code);
    }

    private static string FindRepositoryRoot()
    {
        var current = new DirectoryInfo(AppContext.BaseDirectory);
        while (current is not null && !File.Exists(Path.Combine(current.FullName, "CaptureNote.slnx")))
        {
            current = current.Parent;
        }

        return current?.FullName
            ?? throw new DirectoryNotFoundException("Could not locate CaptureNote.slnx.");
    }

    private static WorkerClientOptions CreateTestOptions() =>
        WorkerClientOptions.Development(
            FindRepositoryRoot(),
            Path.Combine(
                Path.GetTempPath(),
                "CaptureNoteWorkerTests",
                Guid.NewGuid().ToString("N")));
}
