using CaptureNote.Host.Protocol;

namespace CaptureNote.Host.Worker;

public interface IWorkerClient : IAsyncDisposable
{
    Task StartAsync(CancellationToken cancellationToken = default);

    Task<string> PingAsync(CancellationToken cancellationToken = default);

    Task<T> RequestAsync<T>(
        string method,
        object payload,
        CancellationToken cancellationToken = default);

    Task<PreparedCapture> PrepareCaptureAsync(
        PrepareCaptureRequest request,
        CancellationToken cancellationToken = default);

    IAsyncEnumerable<WorkerEvent> RunCaptureJobAsync(
        object request,
        CancellationToken cancellationToken = default);

    Task CancelAsync(string requestId, CancellationToken cancellationToken = default);
}
