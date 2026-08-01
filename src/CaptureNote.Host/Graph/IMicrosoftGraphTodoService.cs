namespace CaptureNote.Host.Graph;

public sealed record GraphDeviceCodeSession(
    string ClientId,
    string Tenant,
    string DeviceCode,
    string UserCode,
    Uri VerificationUri,
    Uri? VerificationUriComplete,
    DateTimeOffset ExpiresAt,
    TimeSpan PollInterval);

public interface IMicrosoftGraphTodoService
{
    Task<bool> IsSignedInAsync(
        string clientId,
        string tenant,
        CancellationToken cancellationToken = default);

    Task<GraphDeviceCodeSession> StartSignInAsync(
        string clientId,
        string tenant,
        CancellationToken cancellationToken = default);

    Task CompleteSignInAsync(
        GraphDeviceCodeSession session,
        CancellationToken cancellationToken = default);

    Task SignOutAsync(CancellationToken cancellationToken = default);

    Task CreateTaskAsync(
        string jobId,
        string clientId,
        string tenant,
        string title,
        CancellationToken cancellationToken = default);
}

public sealed class GraphTodoException(
    string code,
    string message,
    string? operation = null,
    int? httpStatusCode = null,
    string? remoteErrorCode = null) : Exception(message)
{
    public string Code { get; } = code;
    public string? Operation { get; } = operation;
    public int? HttpStatusCode { get; } = httpStatusCode;
    public string? RemoteErrorCode { get; } = remoteErrorCode;
}
