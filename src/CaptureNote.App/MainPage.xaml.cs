using System.Diagnostics;
using System.Text.Json;
using CaptureNote.Host.Protocol;
using CaptureNote_App.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Storage.Pickers;
using WinRT.Interop;

namespace CaptureNote_App;

public sealed partial class MainPage : Page
{
    private AppServices? _services;
    private AppSettings _settings = new();
    private int _processing;
    private string? _failedJobId;
    private CancellationTokenSource? _captureCancellation;

    public MainPage()
    {
        InitializeComponent();
    }

    public async Task InitializeAsync(AppServices services)
    {
        _services = services;
        services.Hotkey.Pressed += Hotkey_Pressed;
        try
        {
            await services.Worker.StartAsync();
            _settings = await services.Worker.RequestAsync<AppSettings>("get_settings", new { });
            PopulateSettings(_settings);
            RegisterHotkey(_settings.Hotkey);
            await RefreshPendingJobsAsync();
            StatusText.Text = _settings.NotesRoot is null
                ? "Choose a notes directory in Settings to begin."
                : "Ready";
        }
        catch (Exception exception)
        {
            ShowMessage("CaptureNote could not start its worker: " + exception.Message, InfoBarSeverity.Error);
            StatusText.Text = "Worker unavailable";
        }
    }

    public Task StartCaptureFromTrayAsync() => StartCaptureAsync(restoreWindow: false);

    private async void CaptureButton_Click(object sender, RoutedEventArgs e) =>
        await StartCaptureAsync(restoreWindow: true);

    private async Task StartCaptureAsync(bool restoreWindow, string? retryJobId = null)
    {
        if (_services is null)
        {
            return;
        }

        if (Interlocked.Exchange(ref _processing, 1) != 0)
        {
            ShowMessage("A capture is already processing.", InfoBarSeverity.Warning);
            return;
        }

        CaptureButton.IsEnabled = false;
        CancelButton.IsEnabled = true;
        _captureCancellation = new CancellationTokenSource();
        var cancellationToken = _captureCancellation.Token;
        ResetProgress();
        try
        {
            if (string.IsNullOrWhiteSpace(_settings.NotesRoot))
            {
                throw new InvalidOperationException("Choose a notes directory in Settings first.");
            }

            string jobId;
            if (retryJobId is null)
            {
                _services.HideWindow();
                var image = await _services.ScreenCapture.CaptureRegionAsync(cancellationToken);
                if (restoreWindow)
                {
                    _services.ShowWindow();
                }

                if (image is null)
                {
                    StatusText.Text = "Capture cancelled";
                    ShowMessage("Screen capture was cancelled or timed out.", InfoBarSeverity.Informational);
                    return;
                }

                var prepared = await _services.Worker.PrepareCaptureAsync(
                    new PrepareCaptureRequest(
                        _settings.NotesRoot,
                        DateTimeOffset.Now,
                        SelectedOcrDisplayName(),
                        _settings.LlmModel),
                    cancellationToken);
                await WriteNewFileAsync(prepared.ScreenshotPath, image.PngBytes);
                jobId = prepared.JobId;
                CapturedIcon.Foreground = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources["AccentTextFillColorPrimaryBrush"];
            }
            else
            {
                jobId = retryJobId;
            }

            _failedJobId = jobId;
            RetryButton.IsEnabled = false;
            DiscardButton.IsEnabled = false;
            StatusText.Text = "Processing...";
            var ocrKey = await _services.Secrets.GetAsync("ocr-api-key") ?? string.Empty;
            var llmKey = await _services.Secrets.GetAsync("llm-api-key") ?? string.Empty;
            var endpoint = _settings.OcrMode == "PaddleOcrVl16"
                ? _settings.PaddleOcrVl16Endpoint
                : _settings.PpOcrV6Endpoint;
            var payload = new Dictionary<string, object>
            {
                ["job_id"] = jobId,
                ["ocr"] = new Dictionary<string, object>
                {
                    ["mode"] = _settings.OcrMode,
                    ["base_url"] = _settings.OcrBaseUrl,
                    ["endpoint"] = endpoint,
                    ["api_key"] = ocrKey,
                    ["auth_scheme"] = _settings.OcrAuthScheme,
                    ["timeout_seconds"] = _settings.RequestTimeoutSeconds,
                },
                ["llm"] = new Dictionary<string, object>
                {
                    ["base_url"] = _settings.LlmBaseUrl,
                    ["model"] = _settings.LlmModel,
                    ["api_key"] = llmKey,
                    ["timeout_seconds"] = _settings.RequestTimeoutSeconds,
                },
                ["prompt"] = _settings.LlmPrompt,
                ["note_template"] = _settings.NoteTemplate,
                ["max_ocr_characters_for_llm"] = _settings.MaxOcrCharactersForLlm,
            };

            await foreach (var workerEvent in _services.Worker.RunCaptureJobAsync(payload, cancellationToken))
            {
                if (workerEvent.Type == "progress" && workerEvent.Payload is JsonElement progress)
                {
                    UpdateProgress(progress.GetProperty("stage").GetString());
                }
                else if (workerEvent.Type == "result" && workerEvent.Payload is JsonElement result)
                {
                    SummaryText.Text = result.GetProperty("summary").GetString() ?? "Completed";
                    ScreenshotPathText.Text = result.GetProperty("screenshot_path").GetString();
                    OcrPathText.Text = result.GetProperty("text_path").GetString();
                    NotePathText.Text = result.GetProperty("note_path").GetString();
                }
            }

            _failedJobId = null;
            StatusText.Text = "Saved";
            ShowMessage("Capture appended to today's note.", InfoBarSeverity.Success);
        }
        catch (OperationCanceledException)
        {
            if (restoreWindow)
            {
                _services.ShowWindow();
            }

            StatusText.Text = "Capture cancelled";
            RetryButton.IsEnabled = _failedJobId is not null;
            DiscardButton.IsEnabled = _failedJobId is not null;
            ShowMessage("Capture cancelled.", InfoBarSeverity.Informational);
        }
        catch (Exception exception)
        {
            if (restoreWindow)
            {
                _services.ShowWindow();
            }

            StatusText.Text = "Capture failed";
            RetryButton.IsEnabled = _failedJobId is not null;
            DiscardButton.IsEnabled = _failedJobId is not null;
            ShowMessage(exception.Message, InfoBarSeverity.Error);
        }
        finally
        {
            _captureCancellation?.Dispose();
            _captureCancellation = null;
            CancelButton.IsEnabled = false;
            CaptureButton.IsEnabled = true;
            Interlocked.Exchange(ref _processing, 0);
        }
    }

    private void CancelButton_Click(object sender, RoutedEventArgs e) =>
        _captureCancellation?.Cancel();

    private async void RetryButton_Click(object sender, RoutedEventArgs e)
    {
        if (_failedJobId is not null)
        {
            await StartCaptureAsync(restoreWindow: false, _failedJobId);
        }
    }

    private async void DiscardButton_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null || _failedJobId is null)
        {
            return;
        }

        try
        {
            _ = await _services.Worker.RequestAsync<DiscardResult>(
                "discard_job",
                new { job_id = _failedJobId });
            _failedJobId = null;
            RetryButton.IsEnabled = false;
            DiscardButton.IsEnabled = false;
            ShowMessage(
                "Pending metadata discarded; saved artifacts were preserved.",
                InfoBarSeverity.Informational);
        }
        catch (Exception exception)
        {
            ShowMessage(exception.Message, InfoBarSeverity.Error);
        }
    }

    private async void ChooseFolder_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null)
        {
            return;
        }

        var picker = new FolderPicker();
        picker.FileTypeFilter.Add("*");
        InitializeWithWindow.Initialize(picker, _services.WindowHandle);
        var folder = await picker.PickSingleFolderAsync();
        if (folder is not null)
        {
            NotesRootBox.Text = folder.Path;
        }
    }

    private async void SaveSettings_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null)
        {
            return;
        }

        try
        {
            var candidate = ReadSettings();
            var registration = _services.Hotkey.TryRegister(candidate.Hotkey);
            if (!registration.Success)
            {
                throw new InvalidOperationException(registration.Error);
            }

            var oldOcrKey = await _services.Secrets.GetAsync("ocr-api-key");
            var oldLlmKey = await _services.Secrets.GetAsync("llm-api-key");
            try
            {
                if (!string.IsNullOrEmpty(OcrKeyBox.Password))
                {
                    await _services.Secrets.SetAsync("ocr-api-key", OcrKeyBox.Password);
                }

                if (!string.IsNullOrEmpty(LlmKeyBox.Password))
                {
                    await _services.Secrets.SetAsync("llm-api-key", LlmKeyBox.Password);
                }

                _ = await _services.Worker.RequestAsync<SaveResult>("save_settings", candidate);
            }
            catch
            {
                await RestoreSecretAsync("ocr-api-key", oldOcrKey);
                await RestoreSecretAsync("llm-api-key", oldLlmKey);
                RegisterHotkey(_settings.Hotkey);
                throw;
            }

            _settings = candidate;
            OcrKeyBox.Password = string.Empty;
            LlmKeyBox.Password = string.Empty;
            HotkeyStatusText.Text = "Registered";
            StatusText.Text = "Ready";
            ShowMessage("Settings saved.", InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowMessage(exception.Message, InfoBarSeverity.Error);
        }
    }

    private async void PreviewTemplate_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null)
        {
            return;
        }

        try
        {
            var result = await _services.Worker.RequestAsync<PreviewResult>(
                "preview_template",
                new { template = TemplateBox.Text });
            TemplatePreviewText.Text = result.Preview;
        }
        catch (Exception exception)
        {
            ShowMessage(exception.Message, InfoBarSeverity.Error);
        }
    }

    private async void TestOcr_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null)
        {
            return;
        }

        string? temporary = null;
        try
        {
            ShowMessage("Select a harmless sample containing readable text.", InfoBarSeverity.Informational);
            var image = await _services.ScreenCapture.CaptureRegionAsync(CancellationToken.None);
            if (image is null)
            {
                return;
            }

            temporary = Path.Combine(Path.GetTempPath(), $"capturenote-test-{Guid.NewGuid():N}.png");
            await WriteNewFileAsync(temporary, image.PngBytes);
            var settings = ReadSettings();
            var key = string.IsNullOrEmpty(OcrKeyBox.Password)
                ? await _services.Secrets.GetAsync("ocr-api-key") ?? string.Empty
                : OcrKeyBox.Password;
            var endpoint = settings.OcrMode == "PaddleOcrVl16"
                ? settings.PaddleOcrVl16Endpoint
                : settings.PpOcrV6Endpoint;
            var result = await _services.Worker.RequestAsync<ProviderTestResult>(
                "test_ocr",
                new
                {
                    png_path = temporary,
                    ocr = new
                    {
                        mode = settings.OcrMode,
                        base_url = settings.OcrBaseUrl,
                        endpoint,
                        api_key = key,
                        auth_scheme = settings.OcrAuthScheme,
                        timeout_seconds = settings.RequestTimeoutSeconds,
                    },
                });
            ShowMessage(
                $"OCR test succeeded in {result.DurationMs} ms ({result.CharacterCount} characters).",
                InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowMessage(exception.Message, InfoBarSeverity.Error);
        }
        finally
        {
            if (temporary is not null)
            {
                File.Delete(temporary);
            }
        }
    }

    private async void TestLlm_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null)
        {
            return;
        }

        try
        {
            var settings = ReadSettings();
            var key = string.IsNullOrEmpty(LlmKeyBox.Password)
                ? await _services.Secrets.GetAsync("llm-api-key") ?? string.Empty
                : LlmKeyBox.Password;
            var result = await _services.Worker.RequestAsync<ProviderTestResult>(
                "test_llm",
                new
                {
                    prompt = settings.LlmPrompt,
                    llm = new
                    {
                        base_url = settings.LlmBaseUrl,
                        model = settings.LlmModel,
                        api_key = key,
                        timeout_seconds = settings.RequestTimeoutSeconds,
                    },
                });
            ShowMessage(
                $"LLM test succeeded in {result.DurationMs} ms ({result.CharacterCount} characters).",
                InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowMessage(exception.Message, InfoBarSeverity.Error);
        }
    }

    private void RestoreTemplate_Click(object sender, RoutedEventArgs e) =>
        TemplateBox.Text = AppSettings.DefaultTemplate;

    private void OpenNote_Click(object sender, RoutedEventArgs e) => OpenPath(NotePathText.Text);

    private void OpenFolder_Click(object sender, RoutedEventArgs e) => OpenPath(_settings.NotesRoot);

    private async Task RefreshPendingJobsAsync()
    {
        if (_services is null)
        {
            return;
        }

        var result = await _services.Worker.RequestAsync<PendingJobsResult>(
            "list_pending_jobs",
            new { });
        var pending = result.Jobs.LastOrDefault();
        if (pending is not null)
        {
            _failedJobId = pending.JobId;
            RetryButton.IsEnabled = true;
            DiscardButton.IsEnabled = true;
            ShowMessage("An incomplete capture can be retried.", InfoBarSeverity.Warning);
        }
    }

    private AppSettings ReadSettings() => new()
    {
        NotesRoot = string.IsNullOrWhiteSpace(NotesRootBox.Text) ? null : NotesRootBox.Text,
        Hotkey = HotkeyBox.Text,
        OcrMode = SelectedTag(OcrModeBox),
        OcrBaseUrl = OcrBaseUrlBox.Text,
        PpOcrV6Endpoint = PpEndpointBox.Text,
        PaddleOcrVl16Endpoint = VlEndpointBox.Text,
        OcrAuthScheme = SelectedTag(OcrAuthBox),
        LlmProvider = SelectedTag(LlmProviderBox),
        LlmBaseUrl = LlmBaseUrlBox.Text,
        LlmModel = LlmModelBox.Text,
        LlmPrompt = PromptBox.Text,
        NoteTemplate = TemplateBox.Text,
        RequestTimeoutSeconds = checked((int)TimeoutBox.Value),
        MaxOcrCharactersForLlm = checked((int)MaxCharactersBox.Value),
    };

    private void PopulateSettings(AppSettings settings)
    {
        NotesRootBox.Text = settings.NotesRoot ?? string.Empty;
        HotkeyBox.Text = settings.Hotkey;
        SelectTag(OcrModeBox, settings.OcrMode);
        OcrBaseUrlBox.Text = settings.OcrBaseUrl;
        PpEndpointBox.Text = settings.PpOcrV6Endpoint;
        VlEndpointBox.Text = settings.PaddleOcrVl16Endpoint;
        SelectTag(OcrAuthBox, settings.OcrAuthScheme);
        SelectTag(LlmProviderBox, settings.LlmProvider);
        LlmBaseUrlBox.Text = settings.LlmBaseUrl;
        LlmModelBox.Text = settings.LlmModel;
        PromptBox.Text = settings.LlmPrompt;
        TemplateBox.Text = settings.NoteTemplate;
        TimeoutBox.Value = settings.RequestTimeoutSeconds;
        MaxCharactersBox.Value = settings.MaxOcrCharactersForLlm;
    }

    private void RegisterHotkey(string gesture)
    {
        if (_services is null)
        {
            return;
        }

        var result = _services.Hotkey.TryRegister(gesture);
        HotkeyStatusText.Text = result.Success ? "Registered" : result.Error;
    }

    private void Hotkey_Pressed(object? sender, EventArgs e) =>
        DispatcherQueue.TryEnqueue(async () => await StartCaptureAsync(restoreWindow: false));

    private void UpdateProgress(string? stage)
    {
        var accent = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources["AccentTextFillColorPrimaryBrush"];
        if (stage is "ImageSaved" or "OcrCompleted" or "TextSaved" or "LlmCompleted" or "NoteAppended")
        {
            CapturedIcon.Foreground = accent;
        }
        if (stage is "OcrCompleted" or "TextSaved" or "LlmCompleted" or "NoteAppended")
        {
            OcrIcon.Foreground = accent;
        }
        if (stage is "LlmCompleted" or "NoteAppended")
        {
            SummaryIcon.Foreground = accent;
        }
        if (stage == "NoteAppended")
        {
            SavedIcon.Foreground = accent;
        }
    }

    private void ResetProgress()
    {
        CapturedIcon.ClearValue(ForegroundProperty);
        OcrIcon.ClearValue(ForegroundProperty);
        SummaryIcon.ClearValue(ForegroundProperty);
        SavedIcon.ClearValue(ForegroundProperty);
    }

    private void ShowMessage(string message, InfoBarSeverity severity)
    {
        MessageBar.Message = message;
        MessageBar.Severity = severity;
        MessageBar.IsOpen = true;
    }

    private string SelectedOcrDisplayName() =>
        _settings.OcrMode == "PaddleOcrVl16" ? "PaddleOCR-VL-1.6" : "PP-OCRv6";

    private static string SelectedTag(ComboBox box) =>
        (box.SelectedItem as ComboBoxItem)?.Tag?.ToString() ?? string.Empty;

    private static void SelectTag(ComboBox box, string value)
    {
        box.SelectedItem = box.Items
            .OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag?.ToString(), value, StringComparison.Ordinal));
    }

    private static async Task WriteNewFileAsync(string path, byte[] bytes)
    {
        var temporary = path + $".tmp-{Guid.NewGuid():N}";
        try
        {
            await using (var stream = new FileStream(
                temporary,
                FileMode.CreateNew,
                FileAccess.Write,
                FileShare.None,
                bufferSize: 81920,
                useAsync: true))
            {
                await stream.WriteAsync(bytes);
                await stream.FlushAsync();
            }

            File.Move(temporary, path, overwrite: false);
        }
        finally
        {
            File.Delete(temporary);
        }
    }

    private async Task RestoreSecretAsync(string name, string? value)
    {
        if (_services is null)
        {
            return;
        }

        if (value is null)
        {
            await _services.Secrets.RemoveAsync(name);
        }
        else
        {
            await _services.Secrets.SetAsync(name, value);
        }
    }

    private static void OpenPath(string? path)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            return;
        }

        Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
    }

    private sealed record SaveResult(bool Saved);
    private sealed record DiscardResult(bool Discarded);
    private sealed record PreviewResult(string Preview);
    private sealed record ProviderTestResult(
        [property: System.Text.Json.Serialization.JsonPropertyName("duration_ms")] int DurationMs,
        [property: System.Text.Json.Serialization.JsonPropertyName("character_count")] int CharacterCount);
    private sealed record PendingJobSummary([property: System.Text.Json.Serialization.JsonPropertyName("job_id")] string JobId);
    private sealed record PendingJobsResult(IReadOnlyList<PendingJobSummary> Jobs);
}
