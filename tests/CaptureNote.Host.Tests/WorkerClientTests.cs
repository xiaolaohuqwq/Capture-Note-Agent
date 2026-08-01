using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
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

    [Fact]
    public async Task RejectsRequestLargerThanProtocolLimitBeforeWritingIt()
    {
        await using var client = new JsonlWorkerClient(CreateTestOptions());
        await client.StartAsync(CancellationToken.None);

        var exception = await Assert.ThrowsAsync<ArgumentException>(
            () => client.RequestAsync<object>(
                "ping",
                new { value = new string('x', WorkerProtocol.MaximumMessageBytes) },
                CancellationToken.None));

        Assert.Contains("message limit", exception.Message, StringComparison.Ordinal);
        Assert.Equal("pong", await client.PingAsync(CancellationToken.None));
    }

    [Fact]
    public async Task AccidentalWorkerStdoutIsAProtocolViolation()
    {
        var repositoryRoot = FindRepositoryRoot();
        var script = Path.Combine(
            repositoryRoot,
            "tests",
            "CaptureNote.Host.Tests",
            "Fixtures",
            "invalid-stdout.ps1");
        await using var client = new JsonlWorkerClient(
            new WorkerClientOptions(
                "powershell",
                ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
                repositoryRoot,
                TimeSpan.FromSeconds(5)));

        var exception = await Assert.ThrowsAsync<WorkerOperationException>(
            () => client.StartAsync(CancellationToken.None));

        Assert.Equal("protocol_violation", exception.Code);
        Assert.DoesNotContain("accidental diagnostic output", exception.Message, StringComparison.Ordinal);
    }

    [Fact]
    public async Task RealWorkerCompletesLocalEndToEndPipelineWithOrderedProgress()
    {
        var testRoot = CreateTemporaryTestRoot();
        await using var provider = new FakeProviderServer();
        await using var client = new JsonlWorkerClient(CreateTestOptions(testRoot.Data));
        try
        {
            await client.StartAsync(CancellationToken.None);
            var prepared = await client.PrepareCaptureAsync(
                new PrepareCaptureRequest(
                    testRoot.Notes,
                    new DateTimeOffset(2026, 7, 30, 12, 34, 56, TimeSpan.FromHours(8)),
                    "PP-OCRv6",
                    "local-model"),
                CancellationToken.None);
            await File.WriteAllBytesAsync(
                prepared.ScreenshotPath,
                [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

            var stages = new List<string>();
            JsonElement? result = null;
            try
            {
                await foreach (var workerEvent in client.RunCaptureJobAsync(
                    CreateCapturePayload(prepared.JobId, provider.BaseUrl),
                    CancellationToken.None))
                {
                    if (workerEvent.Type == "progress"
                        && workerEvent.Payload is JsonElement progress)
                    {
                        stages.Add(progress.GetProperty("stage").GetString()!);
                    }
                    else if (workerEvent.Type == "result")
                    {
                        result = workerEvent.Payload;
                    }
                }
            }
            catch (WorkerOperationException exception)
            {
                await Task.Delay(100, CancellationToken.None);
                var detail = provider.Failure?.GetType().Name
                    ?? ReadLogCategories(testRoot.Data);
                throw new InvalidOperationException($"Local pipeline failed: {detail}", exception);
            }

            Assert.Equal(
                ["ImageSaved", "OcrCompleted", "TextSaved", "LlmCompleted", "NoteAppended"],
                stages);
            Assert.Equal("harmless summary", result?.GetProperty("summary").GetString());
            Assert.Equal("harmless OCR\n", await File.ReadAllTextAsync(prepared.TextPath));
            var note = await File.ReadAllTextAsync(prepared.NotePath);
            Assert.Contains("harmless summary", note, StringComparison.Ordinal);
            Assert.DoesNotContain("<!-- capturenote:", note, StringComparison.Ordinal);
            Assert.Matches(@"(?m)^## \d{2}:\d{2}$", note);
        }
        finally
        {
            await client.DisposeAsync();
            Directory.Delete(testRoot.Root, recursive: true);
        }
    }

    [Fact]
    public async Task CancellingRealWorkerDuringOcrLeavesRetryableImageStage()
    {
        var testRoot = CreateTemporaryTestRoot();
        await using var provider = new FakeProviderServer(blockOcr: true);
        await using var client = new JsonlWorkerClient(CreateTestOptions(testRoot.Data));
        try
        {
            await client.StartAsync(CancellationToken.None);
            var prepared = await client.PrepareCaptureAsync(
                new PrepareCaptureRequest(
                    testRoot.Notes,
                    DateTimeOffset.Now,
                    "PP-OCRv6",
                    "local-model"),
                CancellationToken.None);
            await File.WriteAllBytesAsync(
                prepared.ScreenshotPath,
                [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
            using var cancellation = new CancellationTokenSource();

            var run = ConsumeEventsAsync(
                client.RunCaptureJobAsync(
                    CreateCapturePayload(prepared.JobId, provider.BaseUrl),
                    cancellation.Token));
            await provider.OcrReceived.WaitAsync(TimeSpan.FromSeconds(5));
            cancellation.Cancel();

            await Assert.ThrowsAnyAsync<OperationCanceledException>(() => run);
            await Task.Delay(300, CancellationToken.None);
            var pending = await client.RequestAsync<JsonElement>(
                "list_pending_jobs",
                new { },
                CancellationToken.None);
            var job = Assert.Single(pending.GetProperty("jobs").EnumerateArray());
            Assert.Equal("ImageSaved", job.GetProperty("stage").GetString());
            Assert.True(File.Exists(prepared.ScreenshotPath));
            Assert.False(File.Exists(prepared.TextPath));
        }
        finally
        {
            await client.DisposeAsync();
            Directory.Delete(testRoot.Root, recursive: true);
        }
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

    private static WorkerClientOptions CreateTestOptions(string? dataRoot = null) =>
        WorkerClientOptions.Development(
            FindRepositoryRoot(),
            dataRoot ?? Path.Combine(
                Path.GetTempPath(),
                "CaptureNoteWorkerTests",
                Guid.NewGuid().ToString("N")));

    private static object CreateCapturePayload(string jobId, string baseUrl) => new
    {
        job_id = jobId,
        ocr = new
        {
            mode = "PpOcrV6",
            base_url = baseUrl,
            endpoint = "/ocr",
            api_key = string.Empty,
            auth_scheme = "None",
            timeout_seconds = 30,
        },
        llm = new
        {
            base_url = baseUrl,
            api_key = "local-test-key",
            model = "local-model",
            timeout_seconds = 30,
        },
        prompt = "Summarize only the supplied harmless text.",
        note_template = "## {{captured_at}}\n{{summary}}\n{{screenshot_file}}\n{{text_file}}\n",
        max_ocr_characters_for_llm = 50000,
    };

    private static async Task ConsumeEventsAsync(IAsyncEnumerable<WorkerEvent> events)
    {
        await foreach (var _ in events)
        {
        }
    }

    private static (string Root, string Data, string Notes) CreateTemporaryTestRoot()
    {
        var root = Path.Combine(
            Path.GetTempPath(),
            "CaptureNoteIntegrationTests",
            Guid.NewGuid().ToString("N"));
        var data = Path.Combine(root, "data");
        var notes = Path.Combine(root, "notes");
        Directory.CreateDirectory(data);
        Directory.CreateDirectory(notes);
        return (root, data, notes);
    }

    private static string ReadLogCategories(string dataRoot)
    {
        var logRoot = Path.Combine(dataRoot, "logs");
        if (!Directory.Exists(logRoot))
        {
            return "no worker log";
        }

        return string.Join(
            ", ",
            Directory.EnumerateFiles(logRoot, "*.jsonl")
                .SelectMany(File.ReadLines)
                .Select(ReadLogCategory)
                .Where(category => category is not null));
    }

    private static string? ReadLogCategory(string line)
    {
        using var document = JsonDocument.Parse(line);
        return document.RootElement.GetProperty("category").GetString();
    }

    private sealed class FakeProviderServer : IAsyncDisposable
    {
        private readonly HttpListener _listener = new();
        private readonly CancellationTokenSource _lifetime = new();
        private readonly bool _blockOcr;
        private readonly Task _serverTask;
        private readonly TaskCompletionSource _ocrReceived = new(
            TaskCreationOptions.RunContinuationsAsynchronously);
        private Exception? _failure;

        public FakeProviderServer(bool blockOcr = false)
        {
            _blockOcr = blockOcr;
            var portProbe = new TcpListener(IPAddress.Loopback, 0);
            portProbe.Start();
            var endpoint = (IPEndPoint)portProbe.LocalEndpoint;
            portProbe.Stop();
            BaseUrl = $"http://127.0.0.1:{endpoint.Port}";
            _listener.Prefixes.Add(BaseUrl + "/");
            _listener.Start();
            _serverTask = ServeAsync(_lifetime.Token);
        }

        public string BaseUrl { get; }

        public Task OcrReceived => _ocrReceived.Task;

        public Exception? Failure => Volatile.Read(ref _failure);

        public async ValueTask DisposeAsync()
        {
            _lifetime.Cancel();
            _listener.Close();
            try
            {
                await _serverTask.ConfigureAwait(false);
            }
            catch (OperationCanceledException)
            {
            }

            _lifetime.Dispose();
        }

        private async Task ServeAsync(CancellationToken cancellationToken)
        {
            try
            {
                while (!cancellationToken.IsCancellationRequested)
                {
                    var context = await _listener.GetContextAsync()
                        .WaitAsync(cancellationToken)
                        .ConfigureAwait(false);
                    _ = HandleAndCaptureAsync(context, cancellationToken);
                }
            }
            catch (HttpListenerException) when (cancellationToken.IsCancellationRequested)
            {
            }
            catch (ObjectDisposedException) when (cancellationToken.IsCancellationRequested)
            {
            }
        }

        private async Task HandleAndCaptureAsync(
            HttpListenerContext context,
            CancellationToken cancellationToken)
        {
            try
            {
                await HandleAsync(context, cancellationToken).ConfigureAwait(false);
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
            {
            }
            catch (Exception exception)
            {
                Interlocked.CompareExchange(ref _failure, exception, null);
            }
        }

        private async Task HandleAsync(
            HttpListenerContext context,
            CancellationToken cancellationToken)
        {
            await context.Request.InputStream.CopyToAsync(
                Stream.Null,
                cancellationToken).ConfigureAwait(false);
            var path = context.Request.Url?.AbsolutePath;
            string body;
            if (path == "/ocr")
            {
                _ocrReceived.TrySetResult();
                if (_blockOcr)
                {
                    await Task.Delay(Timeout.InfiniteTimeSpan, cancellationToken)
                        .ConfigureAwait(false);
                }

                body = "{\"requestId\":\"local-ocr\",\"result\":{\"rec_texts\":[\"harmless OCR\"],\"rec_scores\":[0.99]}}";
            }
            else if (path == "/chat/completions")
            {
                var decision = JsonSerializer.Serialize(new
                {
                    summary = "harmless summary",
                    scene_type = "Other",
                    url = string.Empty,
                    favicon_asset = string.Empty,
                    speaker_avatar_asset = string.Empty,
                    chat_name = string.Empty,
                    schedule_message = string.Empty,
                });
                body = JsonSerializer.Serialize(new
                {
                    id = "local-llm",
                    choices = new[] { new { message = new { content = decision } } },
                });
            }
            else
            {
                body = "{}";
            }

            var bodyBytes = Encoding.UTF8.GetBytes(body);
            context.Response.StatusCode = (int)HttpStatusCode.OK;
            context.Response.ContentType = "application/json";
            context.Response.ContentLength64 = bodyBytes.Length;
            context.Response.KeepAlive = false;
            await context.Response.OutputStream.WriteAsync(bodyBytes, cancellationToken)
                .ConfigureAwait(false);
            context.Response.Close();
        }
    }
}
