using System.Net;
using System.Text;
using CaptureNote.Host.Graph;
using CaptureNote.Host.Settings;

namespace CaptureNote.Host.Tests;

public sealed class MicrosoftGraphTodoServiceTests
{
    private static readonly string ClientId = Guid.Parse("11111111-2222-3333-4444-555555555555")
        .ToString("D");

    [Fact]
    public async Task DeviceCodeSignInStoresRefreshTokenAndReportsSignedIn()
    {
        var secrets = new MemorySecretStore();
        var handler = new QueueHandler(
            Json(HttpStatusCode.OK, """
                {
                  "device_code":"device-1",
                  "user_code":"ABCD-EFGH",
                  "verification_uri":"https://microsoft.com/devicelogin",
                  "expires_in":900,
                  "interval":1
                }
                """),
            Json(HttpStatusCode.OK, """
                {"access_token":"access-1","refresh_token":"refresh-1","expires_in":3600}
                """));
        var service = new MicrosoftGraphTodoService(
            new HttpClient(handler),
            secrets,
            Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")));

        var session = await service.StartSignInAsync(ClientId, "common");
        await service.CompleteSignInAsync(session);

        Assert.Equal("ABCD-EFGH", session.UserCode);
        Assert.True(await service.IsSignedInAsync(ClientId, "common"));
        Assert.Contains("refresh-1", await secrets.GetAsync("graph-oauth"));
        Assert.Equal(2, handler.Requests.Count);
        Assert.Contains("Tasks.ReadWrite", handler.Requests[0].Body);
        Assert.DoesNotContain("client_secret", handler.Requests[1].Body);
    }

    [Fact]
    public async Task CreateTaskRefreshesTokenUsesDefaultListAndIsIdempotent()
    {
        var secrets = new MemorySecretStore();
        await secrets.SetAsync(
            "graph-oauth",
            $$"""{"ClientId":"{{ClientId}}","Tenant":"common","RefreshToken":"refresh-1"}""");
        var receiptRoot = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"));
        var handler = new QueueHandler(
            Json(HttpStatusCode.OK, """
                {"access_token":"access-2","refresh_token":"refresh-2","expires_in":3600}
                """),
            Json(HttpStatusCode.OK, """
                {"value":[
                  {"id":"other","displayName":"Other"},
                  {"id":"default-id","displayName":"Tasks","wellknownListName":"defaultList"}
                ]}
                """),
            Json(HttpStatusCode.Created, """{"id":"task-1","title":"Meet at 15:00"}"""));
        var service = new MicrosoftGraphTodoService(
            new HttpClient(handler),
            secrets,
            receiptRoot);

        await service.CreateTaskAsync("abcdef-123456", ClientId, "common", "Meet at 15:00");
        await service.CreateTaskAsync("abcdef-123456", ClientId, "common", "Duplicate");

        Assert.Equal(3, handler.Requests.Count);
        Assert.Equal(string.Empty, handler.Requests[1].Uri.Query);
        Assert.EndsWith("/default-id/tasks", handler.Requests[2].Uri.AbsolutePath);
        Assert.Contains("Meet at 15:00", handler.Requests[2].Body);
        Assert.Equal("Bearer access-2", handler.Requests[1].Authorization);
        Assert.Contains("refresh-2", await secrets.GetAsync("graph-oauth"));
    }

    [Fact]
    public async Task CreateTaskWithoutMatchingSignInFailsBeforeGraphRequest()
    {
        var handler = new QueueHandler();
        var service = new MicrosoftGraphTodoService(
            new HttpClient(handler),
            new MemorySecretStore(),
            Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")));

        var exception = await Assert.ThrowsAsync<GraphTodoException>(() =>
            service.CreateTaskAsync("abcdef", ClientId, "common", "Task"));

        Assert.Equal("graph_not_signed_in", exception.Code);
        Assert.Empty(handler.Requests);
    }

    [Fact]
    public async Task CreateTaskRefreshesAndRetriesOnceAfterUnauthorizedResponse()
    {
        var secrets = new MemorySecretStore();
        await secrets.SetAsync(
            "graph-oauth",
            $$"""{"ClientId":"{{ClientId}}","Tenant":"common","RefreshToken":"refresh-1"}""");
        var handler = new QueueHandler(
            Json(HttpStatusCode.OK, """{"access_token":"access-1","expires_in":3600}"""),
            Json(HttpStatusCode.OK, """
                {"value":[{"id":"default-id","wellknownListName":"defaultList"}]}
                """),
            Json(HttpStatusCode.Unauthorized, """{"error":{"message":"expired"}}"""),
            Json(HttpStatusCode.OK, """{"access_token":"access-2","expires_in":3600}"""),
            Json(HttpStatusCode.Created, """{"id":"task-1"}"""));
        var service = new MicrosoftGraphTodoService(
            new HttpClient(handler),
            secrets,
            Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")));

        await service.CreateTaskAsync("retry-123456", ClientId, "common", "Task");

        Assert.Equal("Bearer access-1", handler.Requests[2].Authorization);
        Assert.Equal("Bearer access-2", handler.Requests[4].Authorization);
    }

    [Fact]
    public async Task GraphRateLimitHasStableErrorCode()
    {
        var secrets = new MemorySecretStore();
        await secrets.SetAsync(
            "graph-oauth",
            $$"""{"ClientId":"{{ClientId}}","Tenant":"common","RefreshToken":"refresh-1"}""");
        var handler = new QueueHandler(
            Json(HttpStatusCode.OK, """{"access_token":"access-1","expires_in":3600}"""),
            Json((HttpStatusCode)429, """{"error":{"message":"slow down"}}"""));
        var service = new MicrosoftGraphTodoService(
            new HttpClient(handler),
            secrets,
            Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")));

        var exception = await Assert.ThrowsAsync<GraphTodoException>(() =>
            service.CreateTaskAsync("limited-123456", ClientId, "common", "Task"));

        Assert.Equal("graph_rate_limited", exception.Code);
        Assert.Equal("list_tasks", exception.Operation);
        Assert.Equal(429, exception.HttpStatusCode);
    }

    [Fact]
    public async Task ListFailurePreservesSafeDiagnosticMetadata()
    {
        var service = CreateSignedInService(
            Json(HttpStatusCode.OK, """{"access_token":"secret-access-token","expires_in":3600}"""),
            Json(HttpStatusCode.NotFound, """
                {"error":{"code":"ErrorItemNotFound","message":"secret-access-token was rejected"}}
                """));

        var exception = await Assert.ThrowsAsync<GraphTodoException>(() =>
            service.CreateTaskAsync("missing-123456", ClientId, "common", "Task"));

        Assert.Equal("graph_request_failed", exception.Code);
        Assert.Equal("list_tasks", exception.Operation);
        Assert.Equal(404, exception.HttpStatusCode);
        Assert.Equal("ErrorItemNotFound", exception.RemoteErrorCode);
        Assert.DoesNotContain("secret-access-token", exception.Message);
    }

    [Fact]
    public async Task CreateFailurePreservesOperationStatusAndRemoteCode()
    {
        var service = CreateSignedInService(
            Json(HttpStatusCode.OK, """{"access_token":"access-1","expires_in":3600}"""),
            Json(HttpStatusCode.OK, """
                {"value":[{"id":"default-id","wellknownListName":"defaultList"}]}
                """),
            Json(HttpStatusCode.BadRequest, """
                {"error":{"code":"invalidRequest","message":"The request was invalid."}}
                """));

        var exception = await Assert.ThrowsAsync<GraphTodoException>(() =>
            service.CreateTaskAsync("invalid-123456", ClientId, "common", "Task"));

        Assert.Equal("create_task", exception.Operation);
        Assert.Equal(400, exception.HttpStatusCode);
        Assert.Equal("invalidRequest", exception.RemoteErrorCode);
    }

    private static MicrosoftGraphTodoService CreateSignedInService(
        params HttpResponseMessage[] responses)
    {
        var secrets = new MemorySecretStore();
        secrets.SetAsync(
                "graph-oauth",
                $$"""{"ClientId":"{{ClientId}}","Tenant":"common","RefreshToken":"refresh-1"}""")
            .GetAwaiter()
            .GetResult();
        return new MicrosoftGraphTodoService(
            new HttpClient(new QueueHandler(responses)),
            secrets,
            Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")));
    }

    private static HttpResponseMessage Json(HttpStatusCode status, string body) =>
        new(status)
        {
            Content = new StringContent(body, Encoding.UTF8, "application/json"),
        };

    private sealed class QueueHandler(params HttpResponseMessage[] responses) : HttpMessageHandler
    {
        private readonly Queue<HttpResponseMessage> _responses = new(responses);

        public List<RecordedRequest> Requests { get; } = [];

        protected override async Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request,
            CancellationToken cancellationToken)
        {
            Requests.Add(new RecordedRequest(
                request.RequestUri!,
                request.Headers.Authorization?.ToString() ?? string.Empty,
                request.Content is null
                    ? string.Empty
                    : await request.Content.ReadAsStringAsync(cancellationToken)));
            if (_responses.Count == 0)
            {
                throw new InvalidOperationException("No fake HTTP response remains.");
            }
            return _responses.Dequeue();
        }
    }

    private sealed record RecordedRequest(Uri Uri, string Authorization, string Body);

    private sealed class MemorySecretStore : ISecretStore
    {
        private readonly Dictionary<string, string> _values = new(StringComparer.Ordinal);

        public Task SetAsync(string name, string value)
        {
            _values[name] = value;
            return Task.CompletedTask;
        }

        public Task<string?> GetAsync(string name) =>
            Task.FromResult(_values.TryGetValue(name, out var value) ? value : null);

        public Task RemoveAsync(string name)
        {
            _values.Remove(name);
            return Task.CompletedTask;
        }
    }
}
