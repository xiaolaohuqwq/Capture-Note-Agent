using System.Text.Json;
using System.Text.Json.Serialization;

namespace CaptureNote.Host.Protocol;

public static class WorkerProtocol
{
    public const int Version = 1;
    public const int MaximumMessageBytes = 1_048_576;

    public static JsonSerializerOptions JsonOptions { get; } = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        DictionaryKeyPolicy = JsonNamingPolicy.SnakeCaseLower,
    };
}

public sealed record WorkerRequest(
    int Version,
    string RequestId,
    string Method,
    object Payload);

public sealed record WorkerEvent
{
    [JsonPropertyName("version")]
    public int Version { get; init; }

    [JsonPropertyName("request_id")]
    public required string RequestId { get; init; }

    [JsonPropertyName("type")]
    public required string Type { get; init; }

    [JsonPropertyName("payload")]
    public JsonElement? Payload { get; init; }

    [JsonPropertyName("code")]
    public string? Code { get; init; }

    [JsonPropertyName("message")]
    public string? Message { get; init; }
}

public sealed record PrepareCaptureRequest(
    string NotesRoot,
    DateTimeOffset CapturedAt,
    string OcrModel,
    string LlmModel);

public sealed record PreparedCapture(
    string JobId,
    DateTimeOffset CapturedAt,
    string ScreenshotPath,
    string TextPath,
    string NotePath,
    string ScreenshotFile,
    string TextFile);

public sealed class WorkerOperationException(string code, string message)
    : Exception(message)
{
    public string Code { get; } = code;
}

