using System.Text.Json;
using System.Text.Json.Nodes;
using CaptureNote.Host.Protocol;

namespace CaptureNote.Host.Tests;

public sealed class ProtocolGoldenTests
{
    [Fact]
    public void CSharpPingRequestMatchesCheckedInGoldenExample()
    {
        var repository = FindRepositoryRoot();
        var expected = JsonNode.Parse(
            File.ReadAllText(
                Path.Combine(repository, "protocol", "v1", "examples", "ping.request.json")));
        var actual = JsonSerializer.SerializeToNode(
            new WorkerRequest(1, "example-ping", "ping", new { }),
            WorkerProtocol.JsonOptions);

        Assert.True(JsonNode.DeepEquals(expected, actual));
    }

    [Fact]
    public void CSharpEventModelReadsCheckedInGoldenResult()
    {
        var repository = FindRepositoryRoot();
        var json = File.ReadAllText(
            Path.Combine(repository, "protocol", "v1", "examples", "ping.result.json"));

        var workerEvent = JsonSerializer.Deserialize<WorkerEvent>(json, WorkerProtocol.JsonOptions);

        Assert.NotNull(workerEvent);
        Assert.Equal(WorkerProtocol.Version, workerEvent.Version);
        Assert.Equal("example-ping", workerEvent.RequestId);
        Assert.Equal("pong", workerEvent.Payload?.GetProperty("message").GetString());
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
}
