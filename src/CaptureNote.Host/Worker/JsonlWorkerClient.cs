using System.Collections.Concurrent;
using System.Diagnostics;
using System.Runtime.CompilerServices;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;
using CaptureNote.Host.Protocol;

namespace CaptureNote.Host.Worker;

public sealed class JsonlWorkerClient(WorkerClientOptions options) : IWorkerClient
{
    private readonly ConcurrentDictionary<string, Channel<WorkerEvent>> _requests = new();
    private readonly SemaphoreSlim _writeLock = new(1, 1);
    private readonly CancellationTokenSource _lifetime = new();
    private Process? _process;
    private Task? _stdoutTask;
    private Task? _stderrTask;
    private int _disposed;

    public async Task StartAsync(CancellationToken cancellationToken = default)
    {
        if (_process is not null)
        {
            return;
        }

        var startInfo = new ProcessStartInfo
        {
            FileName = options.FileName,
            WorkingDirectory = options.WorkingDirectory,
            UseShellExecute = false,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = new UTF8Encoding(false),
            StandardErrorEncoding = new UTF8Encoding(false),
        };
        foreach (var argument in options.Arguments)
        {
            startInfo.ArgumentList.Add(argument);
        }
        if (options.EnvironmentVariables is not null)
        {
            foreach (var pair in options.EnvironmentVariables)
            {
                startInfo.Environment[pair.Key] = pair.Value;
            }
        }

        var process = new Process { StartInfo = startInfo, EnableRaisingEvents = true };
        process.Exited += OnWorkerExited;
        if (!process.Start())
        {
            process.Dispose();
            throw new InvalidOperationException("The CaptureNoteAgent worker did not start.");
        }

        _process = process;
        _stdoutTask = ReadStdoutAsync(process, _lifetime.Token);
        _stderrTask = DrainStderrAsync(process, _lifetime.Token);

        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(options.StartupTimeout);
        try
        {
            await PingAsync(timeout.Token).ConfigureAwait(false);
        }
        catch
        {
            await DisposeAsync().ConfigureAwait(false);
            throw;
        }
    }

    public async Task<string> PingAsync(CancellationToken cancellationToken = default)
    {
        var result = await RequestResultAsync("ping", new { }, cancellationToken).ConfigureAwait(false);
        return result.GetProperty("message").GetString()
            ?? throw new WorkerOperationException("malformed_response", "Worker ping was empty.");
    }

    public async Task<T> RequestAsync<T>(
        string method,
        object payload,
        CancellationToken cancellationToken = default)
    {
        var result = await RequestResultAsync(method, payload, cancellationToken)
            .ConfigureAwait(false);
        return result.Deserialize<T>(WorkerProtocol.JsonOptions)
            ?? throw new WorkerOperationException(
                "malformed_response",
                "Worker returned an empty result.");
    }

    public async Task<PreparedCapture> PrepareCaptureAsync(
        PrepareCaptureRequest request,
        CancellationToken cancellationToken = default)
    {
        var result = await RequestResultAsync("prepare_capture", request, cancellationToken)
            .ConfigureAwait(false);
        return result.Deserialize<PreparedCapture>(WorkerProtocol.JsonOptions)
            ?? throw new WorkerOperationException(
                "malformed_response",
                "Worker returned an empty capture allocation.");
    }

    public IAsyncEnumerable<WorkerEvent> RunCaptureJobAsync(
        object request,
        CancellationToken cancellationToken = default) =>
        RequestEventsAsync("run_capture", request, cancellationToken);

    public async Task CancelAsync(
        string requestId,
        CancellationToken cancellationToken = default)
    {
        _ = await RequestResultAsync(
            "cancel",
            new { request_id = requestId },
            cancellationToken).ConfigureAwait(false);
    }

    public async ValueTask DisposeAsync()
    {
        if (Interlocked.Exchange(ref _disposed, 1) != 0)
        {
            return;
        }

        _lifetime.Cancel();
        var process = Interlocked.Exchange(ref _process, null);
        if (process is not null)
        {
            process.Exited -= OnWorkerExited;
            try
            {
                process.StandardInput.Close();
                using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(2));
                await process.WaitForExitAsync(timeout.Token).ConfigureAwait(false);
            }
            catch (OperationCanceledException)
            {
                process.Kill(entireProcessTree: true);
            }

            process.Dispose();
        }

        if (_stdoutTask is not null || _stderrTask is not null)
        {
            await Task.WhenAll(
                _stdoutTask ?? Task.CompletedTask,
                _stderrTask ?? Task.CompletedTask).ConfigureAwait(false);
        }

        FailAll(new ObjectDisposedException(nameof(JsonlWorkerClient)));
        _writeLock.Dispose();
        _lifetime.Dispose();
    }

    private async Task<JsonElement> RequestResultAsync(
        string method,
        object payload,
        CancellationToken cancellationToken)
    {
        await foreach (var workerEvent in RequestEventsAsync(method, payload, cancellationToken))
        {
            if (workerEvent.Type == "result")
            {
                return workerEvent.Payload
                    ?? throw new WorkerOperationException(
                        "malformed_response",
                        "Worker result did not contain a payload.");
            }
        }

        throw new WorkerOperationException("worker_exit", "Worker request ended without a result.");
    }

    private async IAsyncEnumerable<WorkerEvent> RequestEventsAsync(
        string method,
        object payload,
        [EnumeratorCancellation] CancellationToken cancellationToken)
    {
        EnsureStarted();
        var requestId = Guid.NewGuid().ToString("N");
        var channel = Channel.CreateUnbounded<WorkerEvent>(
            new UnboundedChannelOptions { SingleReader = true, SingleWriter = true });
        if (!_requests.TryAdd(requestId, channel))
        {
            throw new InvalidOperationException("Could not register a unique worker request.");
        }

        using var cancellationRegistration = cancellationToken.Register(
            () => _ = SendCancellationBestEffortAsync(requestId));
        try
        {
            await WriteRequestAsync(
                new WorkerRequest(WorkerProtocol.Version, requestId, method, payload),
                cancellationToken).ConfigureAwait(false);
            await foreach (var workerEvent in channel.Reader.ReadAllAsync(cancellationToken))
            {
                if (workerEvent.Version != WorkerProtocol.Version)
                {
                    throw new WorkerOperationException(
                        "unsupported_version",
                        "Worker returned an unsupported protocol version.");
                }

                if (workerEvent.Type == "error")
                {
                    throw new WorkerOperationException(
                        workerEvent.Code ?? "operation_failed",
                        workerEvent.Message ?? "Worker operation failed.");
                }

                if (workerEvent.Type == "cancelled")
                {
                    throw new OperationCanceledException(
                        workerEvent.Message,
                        cancellationToken);
                }

                yield return workerEvent;
                if (workerEvent.Type == "result")
                {
                    yield break;
                }
            }
        }
        finally
        {
            _requests.TryRemove(requestId, out _);
        }
    }

    private async Task SendCancellationBestEffortAsync(string requestId)
    {
        try
        {
            _ = await RequestResultAsync(
                "cancel",
                new { request_id = requestId },
                CancellationToken.None).ConfigureAwait(false);
        }
        catch (Exception)
        {
        }
    }

    private async Task WriteRequestAsync(WorkerRequest request, CancellationToken cancellationToken)
    {
        var json = JsonSerializer.Serialize(request, WorkerProtocol.JsonOptions);
        if (Encoding.UTF8.GetByteCount(json) > WorkerProtocol.MaximumMessageBytes)
        {
            throw new ArgumentException("Worker request exceeds the protocol message limit.");
        }

        var process = EnsureStarted();
        await _writeLock.WaitAsync(cancellationToken).ConfigureAwait(false);
        try
        {
            await process.StandardInput.WriteLineAsync(json.AsMemory(), cancellationToken)
                .ConfigureAwait(false);
            await process.StandardInput.FlushAsync(cancellationToken).ConfigureAwait(false);
        }
        finally
        {
            _writeLock.Release();
        }
    }

    private async Task ReadStdoutAsync(Process process, CancellationToken cancellationToken)
    {
        try
        {
            while (!cancellationToken.IsCancellationRequested)
            {
                var line = await process.StandardOutput.ReadLineAsync(cancellationToken)
                    .ConfigureAwait(false);
                if (line is null)
                {
                    break;
                }

                if (Encoding.UTF8.GetByteCount(line) > WorkerProtocol.MaximumMessageBytes)
                {
                    throw new WorkerOperationException(
                        "message_too_large",
                        "Worker response exceeded the protocol message limit.");
                }

                WorkerEvent workerEvent;
                try
                {
                    workerEvent = JsonSerializer.Deserialize<WorkerEvent>(
                        line,
                        WorkerProtocol.JsonOptions)
                        ?? throw new JsonException("Empty protocol event.");
                }
                catch (JsonException exception)
                {
                    throw new WorkerOperationException(
                        "protocol_violation",
                        $"Worker stdout was not a JSONL protocol event: {exception.Message}");
                }

                if (_requests.TryGetValue(workerEvent.RequestId, out var channel))
                {
                    await channel.Writer.WriteAsync(workerEvent, cancellationToken)
                        .ConfigureAwait(false);
                    if (workerEvent.Type is "result" or "error" or "cancelled")
                    {
                        channel.Writer.TryComplete();
                    }
                }
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
        }
        catch (Exception exception)
        {
            FailAll(exception);
        }
    }

    private static async Task DrainStderrAsync(
        Process process,
        CancellationToken cancellationToken)
    {
        try
        {
            while (await process.StandardError.ReadLineAsync(cancellationToken).ConfigureAwait(false)
                is not null)
            {
                // Worker stderr is intentionally drained, never copied into user-visible errors.
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
        }
    }

    private Process EnsureStarted()
    {
        if (_process is null)
        {
            throw new InvalidOperationException("Worker client has not been started.");
        }

        if (_process.HasExited)
        {
            throw new WorkerOperationException(
                "worker_exit",
                "CaptureNoteAgent worker exited unexpectedly.");
        }

        return _process;
    }

    private void OnWorkerExited(object? sender, EventArgs args) =>
        FailAll(new WorkerOperationException("worker_exit", "CaptureNoteAgent worker exited unexpectedly."));

    private void FailAll(Exception exception)
    {
        foreach (var channel in _requests.Values)
        {
            channel.Writer.TryComplete(exception);
        }
    }
}
