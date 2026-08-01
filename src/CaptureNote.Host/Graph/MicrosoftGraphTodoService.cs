using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;
using CaptureNote.Host.Settings;

namespace CaptureNote.Host.Graph;

public sealed class MicrosoftGraphTodoService : IMicrosoftGraphTodoService
{
    private const string CredentialName = "graph-oauth";
    private const string Scope = "https://graph.microsoft.com/Tasks.ReadWrite offline_access";
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true,
    };

    private readonly HttpClient _httpClient;
    private readonly ISecretStore _secrets;
    private readonly string _receiptRoot;
    private TokenCache? _tokenCache;

    public MicrosoftGraphTodoService(
        HttpClient httpClient,
        ISecretStore secrets,
        string? receiptRoot = null)
    {
        _httpClient = httpClient;
        _secrets = secrets;
        _receiptRoot = receiptRoot ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "CaptureNote",
            "completed-graph-actions");
    }

    public async Task<bool> IsSignedInAsync(
        string clientId,
        string tenant,
        CancellationToken cancellationToken = default)
    {
        var credential = await LoadCredentialAsync(cancellationToken);
        return credential is not null
            && string.Equals(credential.ClientId, NormalizeClientId(clientId), StringComparison.OrdinalIgnoreCase)
            && string.Equals(credential.Tenant, NormalizeTenant(tenant), StringComparison.OrdinalIgnoreCase)
            && !string.IsNullOrWhiteSpace(credential.RefreshToken);
    }

    public async Task<GraphDeviceCodeSession> StartSignInAsync(
        string clientId,
        string tenant,
        CancellationToken cancellationToken = default)
    {
        clientId = NormalizeClientId(clientId);
        tenant = NormalizeTenant(tenant);
        using var content = new FormUrlEncodedContent(new Dictionary<string, string>
        {
            ["client_id"] = clientId,
            ["scope"] = Scope,
        });
        using var response = await _httpClient.PostAsync(
            AuthorityUri(tenant, "devicecode"),
            content,
            cancellationToken);
        var payload = await ReadJsonAsync<DeviceCodeResponse>(response, cancellationToken);
        if (!response.IsSuccessStatusCode
            || string.IsNullOrWhiteSpace(payload?.DeviceCode)
            || string.IsNullOrWhiteSpace(payload.UserCode)
            || !Uri.TryCreate(payload.VerificationUri, UriKind.Absolute, out var verificationUri))
        {
            throw GraphError("graph_device_code_failed", response.StatusCode, payload?.ErrorDescription);
        }

        Uri.TryCreate(payload.VerificationUriComplete, UriKind.Absolute, out var completeUri);
        return new GraphDeviceCodeSession(
            clientId,
            tenant,
            payload.DeviceCode,
            payload.UserCode,
            verificationUri,
            completeUri,
            DateTimeOffset.UtcNow.AddSeconds(Math.Max(1, payload.ExpiresIn)),
            TimeSpan.FromSeconds(payload.Interval > 0 ? payload.Interval : 5));
    }

    public async Task CompleteSignInAsync(
        GraphDeviceCodeSession session,
        CancellationToken cancellationToken = default)
    {
        var interval = session.PollInterval;
        while (DateTimeOffset.UtcNow < session.ExpiresAt)
        {
            cancellationToken.ThrowIfCancellationRequested();
            await Task.Delay(interval, cancellationToken);
            if (DateTimeOffset.UtcNow >= session.ExpiresAt)
            {
                break;
            }
            var response = await RequestTokenAsync(
                session.Tenant,
                new Dictionary<string, string>
                {
                    ["grant_type"] = "urn:ietf:params:oauth:grant-type:device_code",
                    ["client_id"] = session.ClientId,
                    ["device_code"] = session.DeviceCode,
                },
                cancellationToken);
            if (response.IsSuccess)
            {
                if (string.IsNullOrWhiteSpace(response.RefreshToken))
                {
                    throw new GraphTodoException(
                        "graph_sign_in_failed",
                        "Microsoft sign-in did not return a refresh token.");
                }
                await SaveCredentialAsync(
                    new StoredCredential(session.ClientId, session.Tenant, response.RefreshToken!),
                    cancellationToken);
                _tokenCache = new TokenCache(
                    response.AccessToken!,
                    DateTimeOffset.UtcNow.AddSeconds(Math.Max(1, response.ExpiresIn - 60)));
                return;
            }

            if (response.Error == "slow_down")
            {
                interval += TimeSpan.FromSeconds(5);
            }
            else if (response.Error is not "authorization_pending")
            {
                throw new GraphTodoException(
                    response.Error switch
                    {
                        "authorization_declined" => "graph_authorization_declined",
                        "expired_token" => "graph_device_code_expired",
                        _ => "graph_sign_in_failed",
                    },
                    response.ErrorDescription ?? response.Error ?? "Microsoft sign-in failed.");
            }
        }

        throw new GraphTodoException("graph_device_code_expired", "The device code expired.");
    }

    public async Task SignOutAsync(CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        _tokenCache = null;
        await _secrets.RemoveAsync(CredentialName);
    }

    public async Task CreateTaskAsync(
        string jobId,
        string clientId,
        string tenant,
        string title,
        CancellationToken cancellationToken = default)
    {
        if (string.IsNullOrWhiteSpace(title))
        {
            return;
        }
        if (HasReceipt(jobId))
        {
            return;
        }

        clientId = NormalizeClientId(clientId);
        tenant = NormalizeTenant(tenant);
        var credential = await LoadCredentialAsync(cancellationToken);
        if (credential is null
            || !string.Equals(credential.ClientId, clientId, StringComparison.OrdinalIgnoreCase)
            || !string.Equals(credential.Tenant, tenant, StringComparison.OrdinalIgnoreCase))
        {
            throw new GraphTodoException("graph_not_signed_in", "Microsoft To Do is not signed in.");
        }

        var accessToken = await GetAccessTokenAsync(credential, cancellationToken);
        var listId = await GetDefaultListIdAsync(accessToken, cancellationToken);
        using var request = new HttpRequestMessage(
            HttpMethod.Post,
            $"https://graph.microsoft.com/v1.0/me/todo/lists/{Uri.EscapeDataString(listId)}/tasks")
        {
            Content = JsonContent.Create(new { title = title.Trim() }),
        };
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", accessToken);
        using var response = await _httpClient.SendAsync(request, cancellationToken);
        if (response.StatusCode == HttpStatusCode.Unauthorized)
        {
            _tokenCache = null;
            accessToken = await GetAccessTokenAsync(credential, cancellationToken);
            using var retry = new HttpRequestMessage(
                HttpMethod.Post,
                $"https://graph.microsoft.com/v1.0/me/todo/lists/{Uri.EscapeDataString(listId)}/tasks")
            {
                Content = JsonContent.Create(new { title = title.Trim() }),
            };
            retry.Headers.Authorization = new AuthenticationHeaderValue("Bearer", accessToken);
            using var retryResponse = await _httpClient.SendAsync(retry, cancellationToken);
            await EnsureGraphSuccessAsync(retryResponse, "create_task", cancellationToken);
        }
        else
        {
            await EnsureGraphSuccessAsync(response, "create_task", cancellationToken);
        }

        WriteReceipt(jobId);
    }

    private async Task<string> GetDefaultListIdAsync(
        string accessToken,
        CancellationToken cancellationToken)
    {
        using var request = new HttpRequestMessage(
            HttpMethod.Get,
            "https://graph.microsoft.com/v1.0/me/todo/lists");
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", accessToken);
        using var response = await _httpClient.SendAsync(request, cancellationToken);
        await EnsureGraphSuccessAsync(response, "list_tasks", cancellationToken);
        var payload = await response.Content.ReadFromJsonAsync<TodoListsResponse>(
            JsonOptions,
            cancellationToken);
        var lists = payload?.Value ?? [];
        var selected = lists.FirstOrDefault(
            item => string.Equals(item.WellknownListName, "defaultList", StringComparison.OrdinalIgnoreCase))
            ?? lists.FirstOrDefault();
        if (string.IsNullOrWhiteSpace(selected?.Id))
        {
            throw new GraphTodoException("graph_no_task_list", "No Microsoft To Do task list was found.");
        }
        return selected.Id;
    }

    private async Task<string> GetAccessTokenAsync(
        StoredCredential credential,
        CancellationToken cancellationToken)
    {
        if (_tokenCache is { } cached && cached.ExpiresAt > DateTimeOffset.UtcNow)
        {
            return cached.AccessToken;
        }

        var response = await RequestTokenAsync(
            credential.Tenant,
            new Dictionary<string, string>
            {
                ["grant_type"] = "refresh_token",
                ["client_id"] = credential.ClientId,
                ["refresh_token"] = credential.RefreshToken,
                ["scope"] = Scope,
            },
            cancellationToken);
        if (!response.IsSuccess)
        {
            throw new GraphTodoException(
                response.Error == "invalid_grant" ? "graph_sign_in_expired" : "graph_token_failed",
                response.ErrorDescription ?? response.Error ?? "Microsoft token refresh failed.");
        }

        var refreshToken = string.IsNullOrWhiteSpace(response.RefreshToken)
            ? credential.RefreshToken
            : response.RefreshToken;
        if (!string.Equals(refreshToken, credential.RefreshToken, StringComparison.Ordinal))
        {
            await SaveCredentialAsync(
                credential with { RefreshToken = refreshToken },
                cancellationToken);
        }
        _tokenCache = new TokenCache(
            response.AccessToken!,
            DateTimeOffset.UtcNow.AddSeconds(Math.Max(1, response.ExpiresIn - 60)));
        return response.AccessToken!;
    }

    private async Task<TokenResponse> RequestTokenAsync(
        string tenant,
        Dictionary<string, string> values,
        CancellationToken cancellationToken)
    {
        using var content = new FormUrlEncodedContent(values);
        using var response = await _httpClient.PostAsync(
            AuthorityUri(tenant, "token"),
            content,
            cancellationToken);
        var payload = await ReadJsonAsync<TokenPayload>(response, cancellationToken);
        return new TokenResponse(
            response.IsSuccessStatusCode && !string.IsNullOrWhiteSpace(payload?.AccessToken),
            payload?.AccessToken,
            payload?.RefreshToken,
            payload?.ExpiresIn ?? 0,
            payload?.Error,
            payload?.ErrorDescription);
    }

    private async Task<StoredCredential?> LoadCredentialAsync(CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var value = await _secrets.GetAsync(CredentialName);
        if (string.IsNullOrWhiteSpace(value))
        {
            return null;
        }
        try
        {
            return JsonSerializer.Deserialize<StoredCredential>(value, JsonOptions);
        }
        catch (JsonException)
        {
            return null;
        }
    }

    private async Task SaveCredentialAsync(
        StoredCredential credential,
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        await _secrets.SetAsync(CredentialName, JsonSerializer.Serialize(credential));
    }

    private static async Task<T?> ReadJsonAsync<T>(
        HttpResponseMessage response,
        CancellationToken cancellationToken)
    {
        try
        {
            return await response.Content.ReadFromJsonAsync<T>(JsonOptions, cancellationToken);
        }
        catch (JsonException)
        {
            return default;
        }
    }

    private static async Task EnsureGraphSuccessAsync(
        HttpResponseMessage response,
        string operation,
        CancellationToken cancellationToken)
    {
        if (response.IsSuccessStatusCode)
        {
            return;
        }
        var payload = await ReadJsonAsync<GraphErrorResponse>(response, cancellationToken);
        var code = response.StatusCode switch
        {
            HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden => "graph_permission_denied",
            (HttpStatusCode)429 => "graph_rate_limited",
            _ => "graph_request_failed",
        };
        throw new GraphTodoException(
            code,
            $"Microsoft Graph returned HTTP {(int)response.StatusCode}.",
            operation,
            (int)response.StatusCode,
            NormalizeRemoteErrorCode(payload?.Error?.Code));
    }

    private static string? NormalizeRemoteErrorCode(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return null;
        }
        var normalized = value.Trim();
        return normalized.Length <= 80
            && normalized.All(character => char.IsLetterOrDigit(character)
                || character is '.' or '_' or '-')
            ? normalized
            : null;
    }

    private static GraphTodoException GraphError(
        string code,
        HttpStatusCode statusCode,
        string? description) =>
        new(code, description ?? $"Microsoft identity platform returned HTTP {(int)statusCode}.");

    private static string NormalizeClientId(string value)
    {
        if (!Guid.TryParse(value.Trim(), out var clientId))
        {
            throw new GraphTodoException("graph_client_id_invalid", "The Graph client ID is invalid.");
        }
        return clientId.ToString("D");
    }

    private static string NormalizeTenant(string value)
    {
        var tenant = string.IsNullOrWhiteSpace(value) ? "common" : value.Trim();
        if (tenant.Length > 256 || tenant.Any(character => !(char.IsLetterOrDigit(character)
            || character is '-' or '.')))
        {
            throw new GraphTodoException("graph_tenant_invalid", "The Microsoft tenant is invalid.");
        }
        return tenant;
    }

    private static Uri AuthorityUri(string tenant, string endpoint) =>
        new($"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/{endpoint}");

    private bool HasReceipt(string jobId) => File.Exists(ReceiptPath(jobId));

    private void WriteReceipt(string jobId)
    {
        Directory.CreateDirectory(_receiptRoot);
        File.WriteAllText(ReceiptPath(jobId), DateTimeOffset.UtcNow.ToString("O"));
    }

    private string ReceiptPath(string jobId)
    {
        var safeJobId = new string(jobId.Where(character => char.IsLetterOrDigit(character) || character == '-').ToArray());
        if (safeJobId.Length < 6)
        {
            throw new ArgumentException("The job ID is invalid.", nameof(jobId));
        }
        return Path.Combine(_receiptRoot, $"{safeJobId}.receipt");
    }

    private sealed record StoredCredential(string ClientId, string Tenant, string RefreshToken);
    private sealed record TokenCache(string AccessToken, DateTimeOffset ExpiresAt);
    private sealed record TokenResponse(
        bool IsSuccess,
        string? AccessToken,
        string? RefreshToken,
        int ExpiresIn,
        string? Error,
        string? ErrorDescription);

    private sealed record DeviceCodeResponse(
        [property: JsonPropertyName("device_code")] string? DeviceCode,
        [property: JsonPropertyName("user_code")] string? UserCode,
        [property: JsonPropertyName("verification_uri")] string? VerificationUri,
        [property: JsonPropertyName("verification_uri_complete")] string? VerificationUriComplete,
        [property: JsonPropertyName("expires_in")] int ExpiresIn,
        [property: JsonPropertyName("interval")] int Interval,
        [property: JsonPropertyName("error")] string? Error,
        [property: JsonPropertyName("error_description")] string? ErrorDescription);

    private sealed record TokenPayload(
        [property: JsonPropertyName("access_token")] string? AccessToken,
        [property: JsonPropertyName("refresh_token")] string? RefreshToken,
        [property: JsonPropertyName("expires_in")] int ExpiresIn,
        [property: JsonPropertyName("error")] string? Error,
        [property: JsonPropertyName("error_description")] string? ErrorDescription);

    private sealed record TodoListsResponse(IReadOnlyList<TodoList>? Value);
    private sealed record TodoList(string? Id, string? DisplayName, string? WellknownListName);
    private sealed record GraphErrorResponse(GraphErrorBody? Error);
    private sealed record GraphErrorBody(string? Code, string? Message);
}
