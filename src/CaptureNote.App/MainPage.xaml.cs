using System.ComponentModel;
using System.Diagnostics;
using System.Text.Json;
using CaptureNote.Host.Graph;
using CaptureNote.Host.Protocol;
using CaptureNote.Host.Settings;
using CaptureNote_App.Services;
using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage.Pickers;
using Windows.System;
using Windows.UI.Core;
using WinRT.Interop;

namespace CaptureNote_App;

public sealed partial class MainPage : Page
{
    private AppServices? _services;
    private AppSettings _settings = new();
    private int _processing;
    private string? _failedJobId;
    private CancellationTokenSource? _captureCancellation;
    private readonly Dictionary<string, PendingJobSummary> _pendingJobs = new(StringComparer.Ordinal);
    private readonly Stopwatch _elapsed = new();
    private readonly DispatcherTimer _elapsedTimer = new() { Interval = TimeSpan.FromSeconds(1) };
    private string _statusKey = "StatusStarting";
    private bool _applyingLanguage;
    private bool _populatingSettings;
    private bool _ocrKeyConfigured;
    private bool _contextOcrKeyConfigured;
    private bool _llmKeyConfigured;
    private bool _graphSignedIn;
    private string _graphDeviceCode = string.Empty;
    private string _lastScheduleMessage = string.Empty;

    public MainPage()
    {
        InitializeComponent();
        _elapsedTimer.Tick += (_, _) => UpdateElapsed();
        SelectTag(LanguageBox, "zh-CN");
        ApplyLanguage("zh-CN");
        UpdateConditionalSettings();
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
            await RefreshSecretStatusAsync();
            await RefreshGraphStatusAsync();
            RegisterHotkey(_settings.Hotkey);
            await RefreshPendingJobsAsync();
            SetStatus(_settings.NotesRoot is null ? "StatusChooseNotes" : "StatusReady");
        }
        catch (Exception exception)
        {
            ShowMessage(UiStrings.Format("WorkerStartFailed", LocalizeException(exception)), InfoBarSeverity.Error);
            SetStatus("StatusWorkerUnavailable");
        }
    }

    private void OpenSettingsButton_Click(object sender, RoutedEventArgs e)
    {
        CaptureView.Visibility = Visibility.Collapsed;
        SettingsView.Visibility = Visibility.Visible;
        SettingsScrollViewer.ChangeView(null, 0, null, true);
        BackToCaptureButton.Focus(FocusState.Programmatic);
    }

    private async void BackToCaptureButton_Click(object sender, RoutedEventArgs e)
    {
        if (await SaveSettingsAsync())
        {
            SettingsView.Visibility = Visibility.Collapsed;
            CaptureView.Visibility = Visibility.Visible;
            OpenSettingsButton.Focus(FocusState.Programmatic);
        }
    }

    private void ContentView_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (ReferenceEquals(sender, CaptureView))
        {
            CaptureLayout.Width = Math.Min(1100, e.NewSize.Width);
        }
        else if (ReferenceEquals(sender, SettingsView))
        {
            var width = Math.Min(900, e.NewSize.Width);
            SettingsHeader.Width = width;
            SettingsLayout.Width = width;
        }
    }

    private void LanguageBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_applyingLanguage)
        {
            ApplyLanguage(SelectedTag(LanguageBox));
        }
    }

    private void OcrModeBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_populatingSettings && OcrBaseUrlBox is not null && OcrAuthBox is not null)
        {
            if (SelectedTag(OcrModeBox) != "Custom")
            {
                OcrBaseUrlBox.Text = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs";
                SelectTag(OcrAuthBox, "Bearer");
            }
        }

        UpdateConditionalSettings();
    }

    private void ContextOcrModeBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_populatingSettings && ContextOcrUrlBox is not null && ContextOcrAuthBox is not null)
        {
            var mode = SelectedTag(ContextOcrModeBox);
            if (mode != "Custom")
            {
                ContextOcrUrlBox.Text = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs";
                SelectTag(ContextOcrAuthBox, "Bearer");
            }
        }

        UpdateConditionalSettings();
    }

    private void OcrAuthBox_SelectionChanged(object sender, SelectionChangedEventArgs e) =>
        UpdateConditionalSettings();

    private void ContextOcrAuthBox_SelectionChanged(object sender, SelectionChangedEventArgs e) =>
        UpdateConditionalSettings();

    private void ScheduleModeBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        UpdateScheduleSettings();
        _ = RefreshGraphStatusAsync();
    }

    private void HotkeyBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        e.Handled = true;
        if (e.Key is VirtualKey.Control or VirtualKey.Menu or VirtualKey.Shift
            or VirtualKey.LeftWindows or VirtualKey.RightWindows)
        {
            return;
        }

        if (e.Key is VirtualKey.Back or VirtualKey.Delete)
        {
            HotkeyBox.Text = string.Empty;
            return;
        }

        var key = FormatShortcutKey(e.Key);
        var modifiers = new List<string>(capacity: 4);
        AddModifierIfDown(modifiers, VirtualKey.Control, "Ctrl");
        AddModifierIfDown(modifiers, VirtualKey.Menu, "Alt");
        AddModifierIfDown(modifiers, VirtualKey.Shift, "Shift");
        if (IsKeyDown(VirtualKey.LeftWindows) || IsKeyDown(VirtualKey.RightWindows))
        {
            modifiers.Add("Win");
        }

        if (key is null || modifiers.Count == 0)
        {
            ShowMessage(T("InvalidShortcut"), InfoBarSeverity.Error);
            return;
        }

        modifiers.Add(key);
        HotkeyBox.Text = string.Join('+', modifiers);
    }

    private void UpdateConditionalSettings()
    {
        if (OcrCredentialPanel is null
            || ContextOcrCredentialPanel is null
            || OcrBaseUrlBox is null
            || OcrAuthBox is null
            || ContextOcrAuthBox is null)
        {
            return;
        }

        var selectedIsCustom = SelectedTag(OcrModeBox) == "Custom";
        OcrBaseUrlBox.IsEnabled = selectedIsCustom;
        OcrAuthBox.IsEnabled = selectedIsCustom;
        OcrCredentialPanel.Visibility = SelectedTag(OcrAuthBox) == "None"
            ? Visibility.Collapsed
            : Visibility.Visible;
        var contextIsCustom = SelectedTag(ContextOcrModeBox) == "Custom";
        ContextOcrUrlBox.IsEnabled = contextIsCustom;
        ContextOcrAuthBox.IsEnabled = contextIsCustom;
        ContextOcrCredentialPanel.Visibility = SelectedTag(ContextOcrAuthBox) == "None"
            ? Visibility.Collapsed
            : Visibility.Visible;
        UpdateScheduleSettings();
    }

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
            ShowMessage(T("AlreadyProcessing"), InfoBarSeverity.Warning);
            return;
        }

        CaptureButton.IsEnabled = false;
        CancelButton.IsEnabled = true;
        _captureCancellation = new CancellationTokenSource();
        _elapsed.Restart();
        _elapsedTimer.Start();
        UpdateElapsed();
        var cancellationToken = _captureCancellation.Token;
        ResetProgress();
        try
        {
            if (string.IsNullOrWhiteSpace(_settings.NotesRoot))
            {
                throw new InvalidOperationException(T("ChooseNotesFirst"));
            }

            string jobId;
            if (retryJobId is null)
            {
                _services.MinimizeWindow();
                var images = await _services.ScreenCapture.CaptureAsync(
                    TimeSpan.FromMilliseconds(_settings.ContextCaptureDelayMs),
                    cancellationToken);
                if (images is null)
                {
                    if (restoreWindow)
                    {
                        _services.ShowWindow();
                    }

                    SetStatus("StatusCancelled");
                    ShowMessage(T("CaptureTimedOut"), InfoBarSeverity.Informational);
                    return;
                }

                SetStatus("StatusProcessing");
                if (restoreWindow)
                {
                    _services.ShowWindow();
                }

                var prepared = await _services.Worker.PrepareCaptureAsync(
                    new PrepareCaptureRequest(
                        _settings.NotesRoot,
                        DateTimeOffset.Now,
                        SelectedOcrDisplayName(),
                        _settings.LlmModel,
                        images.SelectionBounds,
                        images.ForegroundWindow),
                    cancellationToken);
                await WriteNewFileAsync(prepared.ContextScreenshotPath, images.Context.PngBytes);
                await WriteNewFileAsync(prepared.ScreenshotPath, images.Region.PngBytes);
                jobId = prepared.JobId;
                UpdateProgress("Captured");
            }
            else
            {
                jobId = retryJobId;
            }

            _failedJobId = jobId;
            RetryButton.IsEnabled = false;
            DiscardButton.IsEnabled = false;
            SetStatus("StatusProcessing");
            var ocrKey = await _services.Secrets.GetAsync("ocr-api-key") ?? string.Empty;
            var contextOcrKey = await _services.Secrets.GetAsync("context-ocr-api-key")
                ?? ocrKey;
            var llmKey = await _services.Secrets.GetAsync("llm-api-key") ?? string.Empty;
            if (_settings.OcrAuthScheme != "None" && string.IsNullOrWhiteSpace(ocrKey))
            {
                throw new InvalidOperationException(T("OcrKeyRequired"));
            }

            if (_settings.ContextOcrAuthScheme != "None"
                && string.IsNullOrWhiteSpace(contextOcrKey))
            {
                throw new InvalidOperationException(T("ContextOcrKeyRequired"));
            }

            if (string.IsNullOrWhiteSpace(llmKey))
            {
                throw new InvalidOperationException(T("LlmKeyRequired"));
            }

            _pendingJobs.TryGetValue(jobId, out var pendingJob);
            var jobOcrMode = pendingJob?.OcrModel switch
            {
                "Custom" => "Custom",
                null => "PpOcrV6",
                _ => "PpOcrV6",
            };
            var jobLlmModel = pendingJob?.LlmModel ?? _settings.LlmModel;
            if (!TrySplitOcrUrl(_settings.SimpleOcrUrl, out var simpleBaseUrl, out var simpleEndpoint)
                || !TrySplitOcrUrl(
                    _settings.ContextOcrUrl,
                    out var contextBaseUrl,
                    out var contextEndpoint))
            {
                throw new InvalidOperationException(T("InvalidOcrUrl"));
            }
            var payload = new Dictionary<string, object>
            {
                ["job_id"] = jobId,
                ["ocr"] = new Dictionary<string, object>
                {
                    ["mode"] = jobOcrMode,
                    ["base_url"] = simpleBaseUrl,
                    ["endpoint"] = simpleEndpoint,
                    ["api_key"] = ocrKey,
                    ["auth_scheme"] = _settings.OcrAuthScheme,
                    ["timeout_seconds"] = AppSettings.DefaultRequestTimeoutSeconds,
                },
                ["context_ocr"] = new Dictionary<string, object>
                {
                    ["mode"] = _settings.ContextOcrMode,
                    ["base_url"] = contextBaseUrl,
                    ["endpoint"] = contextEndpoint,
                    ["api_key"] = contextOcrKey,
                    ["auth_scheme"] = _settings.ContextOcrAuthScheme,
                    ["timeout_seconds"] = AppSettings.DefaultRequestTimeoutSeconds,
                },
                ["llm"] = new Dictionary<string, object>
                {
                    ["base_url"] = _settings.LlmBaseUrl,
                    ["model"] = jobLlmModel,
                    ["api_key"] = llmKey,
                    ["timeout_seconds"] = AppSettings.DefaultRequestTimeoutSeconds,
                },
                ["prompt"] = _settings.LlmPrompt,
                ["note_template"] = _settings.NoteTemplate,
                ["schedule"] = new Dictionary<string, object>
                {
                    ["enabled"] = _settings.ScheduleEnabled,
                    ["mode"] = _settings.ScheduleMode,
                    ["command_template"] = _settings.ScheduleCommandTemplate,
                    ["timeout_seconds"] = 30,
                },
                ["max_ocr_characters_for_llm"] = _settings.MaxOcrCharactersForLlm,
            };

            var scheduleActionFailed = false;
            var scheduleActionError = string.Empty;
            var scheduleMessage = string.Empty;
            await foreach (var workerEvent in _services.Worker.RunCaptureJobAsync(payload, cancellationToken))
            {
                if (workerEvent.Type == "progress" && workerEvent.Payload is JsonElement progress)
                {
                    UpdateProgress(progress.GetProperty("stage").GetString());
                }
                else if (workerEvent.Type == "result" && workerEvent.Payload is JsonElement result)
                {
                    SummaryText.Text = result.GetProperty("summary").GetString() ?? T("Completed");
                    ScreenshotPathText.Text = result.GetProperty("screenshot_path").GetString();
                    OcrPathText.Text = result.GetProperty("text_path").GetString();
                    NotePathText.Text = result.GetProperty("note_path").GetString();
                    if (result.TryGetProperty("schedule_message", out var message))
                    {
                        scheduleMessage = message.GetString() ?? string.Empty;
                    }
                    _lastScheduleMessage = scheduleMessage;
                    UpdateScheduleResult();
                    if (result.TryGetProperty("schedule_action_succeeded", out var succeeded)
                        && succeeded.ValueKind == JsonValueKind.False)
                    {
                        scheduleActionFailed = true;
                    }
                }
            }

            if (_settings.ScheduleEnabled
                && _settings.ScheduleMode == "Graph"
                && !string.IsNullOrWhiteSpace(scheduleMessage))
            {
                try
                {
                    await _services.GraphTodo.CreateTaskAsync(
                        jobId,
                        _settings.GraphClientId,
                        "common",
                        scheduleMessage,
                        cancellationToken);
                }
                catch (GraphTodoException exception)
                {
                    scheduleActionFailed = true;
                    scheduleActionError = LocalizeException(exception);
                }
            }

            _failedJobId = null;
            SetStatus("StatusSaved");
            ShowMessage(
                scheduleActionFailed
                    ? scheduleActionError.Length > 0
                        ? UiStrings.Format("ScheduleActionFailedDetail", scheduleActionError)
                        : T("ScheduleActionFailed")
                    : T("CaptureSavedMessage"),
                scheduleActionFailed ? InfoBarSeverity.Warning : InfoBarSeverity.Success);
            await RefreshPendingJobsAsync(showNotification: false);
        }
        catch (OperationCanceledException)
        {
            if (restoreWindow)
            {
                _services.ShowWindow();
            }

            SetStatus("StatusCancelled");
            RetryButton.IsEnabled = _failedJobId is not null;
            DiscardButton.IsEnabled = _failedJobId is not null;
            ShowMessage(T("CaptureCancelledMessage"), InfoBarSeverity.Informational);
            await RefreshPendingJobsAsync(showNotification: false);
        }
        catch (Exception exception)
        {
            if (restoreWindow)
            {
                _services.ShowWindow();
            }

            SetStatus("StatusFailed");
            RetryButton.IsEnabled = _failedJobId is not null;
            DiscardButton.IsEnabled = _failedJobId is not null;
            ShowError(exception);
            await RefreshPendingJobsAsync(showNotification: false);
        }
        finally
        {
            _elapsed.Stop();
            _elapsedTimer.Stop();
            UpdateElapsed();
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
            await RefreshPendingJobsAsync(showNotification: false);
            ShowMessage(
                T("MetadataDiscarded"),
                InfoBarSeverity.Informational);
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
    }

    private async void ChooseFolder_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null)
        {
            return;
        }

        try
        {
            var picker = new FolderPicker();
            picker.FileTypeFilter.Add("*");
            InitializeWithWindow.Initialize(picker, _services.WindowHandle);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is not null)
            {
                NotesRootBox.Text = folder.Path;
            }
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
    }

    private async void SaveSettings_Click(object sender, RoutedEventArgs e) =>
        _ = await SaveSettingsAsync();

    private async void ResetSettingsButton_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null)
        {
            return;
        }

        var confirmation = new ContentDialog
        {
            XamlRoot = XamlRoot,
            Title = T("ResetSettingsTitle"),
            Content = T("ResetSettingsConfirmation"),
            PrimaryButtonText = T("ResetSettingsConfirm"),
            CloseButtonText = T("Cancel"),
            DefaultButton = ContentDialogButton.Close,
        };
        if (await confirmation.ShowAsync() != ContentDialogResult.Primary)
        {
            return;
        }

        var defaults = new AppSettings();
        ResetSettingsButton.IsEnabled = false;
        SaveSettingsButton.IsEnabled = false;
        BackToCaptureButton.IsEnabled = false;
        try
        {
            var registration = _services.Hotkey.TryRegister(defaults.Hotkey);
            if (!registration.Success)
            {
                ShowMessage(T(registration.ErrorKey ?? "InvalidShortcut"), InfoBarSeverity.Error);
                return;
            }

            try
            {
                var saver = new LogicalSettingsSaver(_services.Secrets);
                await saver.SaveAsync(
                    new Dictionary<string, string?>
                    {
                        ["ocr-api-key"] = string.Empty,
                        ["context-ocr-api-key"] = string.Empty,
                        ["llm-api-key"] = string.Empty,
                        ["graph-oauth"] = string.Empty,
                    },
                    async cancellationToken =>
                    {
                        _ = await _services.Worker.RequestAsync<SaveResult>(
                            "save_settings",
                            defaults,
                            cancellationToken);
                    });
            }
            catch
            {
                RegisterHotkey(_settings.Hotkey);
                throw;
            }

            _settings = defaults;
            _graphSignedIn = false;
            _graphDeviceCode = string.Empty;
            OcrKeyBox.Password = string.Empty;
            ContextOcrKeyBox.Password = string.Empty;
            LlmKeyBox.Password = string.Empty;
            PopulateSettings(defaults);
            await RefreshSecretStatusAsync();
            await RefreshGraphStatusAsync();
            SetStatus("StatusChooseNotes");
            ShowMessage(T("SettingsReset"), InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
        finally
        {
            ResetSettingsButton.IsEnabled = true;
            SaveSettingsButton.IsEnabled = true;
            BackToCaptureButton.IsEnabled = true;
        }
    }

    private async Task<bool> SaveSettingsAsync()
    {
        if (_services is null)
        {
            return false;
        }

        SaveSettingsButton.IsEnabled = false;
        ResetSettingsButton.IsEnabled = false;
        BackToCaptureButton.IsEnabled = false;
        try
        {
            if (!ValidateSettingsFields())
            {
                return false;
            }

            var candidate = ReadSettings();
            var registration = _services.Hotkey.TryRegister(candidate.Hotkey);
            if (!registration.Success)
            {
                ShowMessage(T(registration.ErrorKey ?? "InvalidShortcut"), InfoBarSeverity.Error);
                HotkeyBox.Focus(FocusState.Programmatic);
                return false;
            }

            try
            {
                var saver = new LogicalSettingsSaver(_services.Secrets);
                await saver.SaveAsync(
                    new Dictionary<string, string?>
                    {
                        ["ocr-api-key"] = string.IsNullOrEmpty(OcrKeyBox.Password)
                            ? null
                            : OcrKeyBox.Password,
                        ["context-ocr-api-key"] = string.IsNullOrEmpty(ContextOcrKeyBox.Password)
                            ? null
                            : ContextOcrKeyBox.Password,
                        ["llm-api-key"] = string.IsNullOrEmpty(LlmKeyBox.Password)
                            ? null
                            : LlmKeyBox.Password,
                    },
                    async cancellationToken =>
                    {
                        _ = await _services.Worker.RequestAsync<SaveResult>(
                            "save_settings",
                            candidate,
                            cancellationToken);
                    });
            }
            catch
            {
                RegisterHotkey(_settings.Hotkey);
                throw;
            }

            _settings = candidate;
            OcrKeyBox.Password = string.Empty;
            ContextOcrKeyBox.Password = string.Empty;
            LlmKeyBox.Password = string.Empty;
            await RefreshSecretStatusAsync();
            await RefreshGraphStatusAsync();
            SetStatus("StatusReady");
            ShowMessage(T("SettingsSaved"), InfoBarSeverity.Success);
            return true;
        }
        catch (Exception exception)
        {
            ShowError(exception);
            return false;
        }
        finally
        {
            SaveSettingsButton.IsEnabled = true;
            ResetSettingsButton.IsEnabled = true;
            BackToCaptureButton.IsEnabled = true;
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
            ShowError(exception);
        }
    }

    private async void TestOcr_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var settings = ReadSettings();
            await TestOcrAsync(
                settings.OcrMode,
                settings.SimpleOcrUrl,
                settings.OcrAuthScheme,
                OcrKeyBox,
                "ocr-api-key",
                "OcrKeyRequired");
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
    }

    private async void TestContextOcr_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var settings = ReadSettings();
            await TestOcrAsync(
                settings.ContextOcrMode,
                settings.ContextOcrUrl,
                settings.ContextOcrAuthScheme,
                ContextOcrKeyBox,
                "context-ocr-api-key",
                "ContextOcrKeyRequired");
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
    }

    private async Task TestOcrAsync(
        string mode,
        string url,
        string authScheme,
        PasswordBox keyBox,
        string secretName,
        string missingKeyMessage)
    {
        if (_services is null)
        {
            return;
        }

        string? temporary = null;
        try
        {
            ShowMessage(T("SelectHarmlessSample"), InfoBarSeverity.Informational);
            var image = await _services.ScreenCapture.CaptureRegionAsync(CancellationToken.None);
            if (image is null)
            {
                return;
            }

            temporary = Path.Combine(Path.GetTempPath(), $"capturenote-test-{Guid.NewGuid():N}.png");
            await WriteNewFileAsync(temporary, image.PngBytes);
            var key = string.IsNullOrEmpty(keyBox.Password)
                ? await _services.Secrets.GetAsync(secretName) ?? string.Empty
                : keyBox.Password;
            if (authScheme != "None" && string.IsNullOrWhiteSpace(key))
            {
                throw new InvalidOperationException(T(missingKeyMessage));
            }
            if (!TrySplitOcrUrl(url, out var baseUrl, out var endpoint))
            {
                throw new InvalidOperationException(T("InvalidOcrUrl"));
            }
            var result = await _services.Worker.RequestAsync<ProviderTestResult>(
                "test_ocr",
                new
                {
                    png_path = temporary,
                    ocr = new
                    {
                        mode,
                        base_url = baseUrl,
                        endpoint,
                        api_key = key,
                        auth_scheme = authScheme,
                        timeout_seconds = AppSettings.DefaultRequestTimeoutSeconds,
                    },
                });
            ShowMessage(
                UiStrings.Format("OcrTestSucceeded", result.DurationMs, result.CharacterCount),
                InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowError(exception);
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
                        timeout_seconds = AppSettings.DefaultRequestTimeoutSeconds,
                    },
                });
            ShowMessage(
                UiStrings.Format("LlmTestSucceeded", result.DurationMs, result.CharacterCount),
                InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
    }

    private void RestoreTemplate_Click(object sender, RoutedEventArgs e) =>
        TemplateBox.Text = AppSettings.DefaultTemplate;

    private void RestorePrompt_Click(object sender, RoutedEventArgs e) =>
        PromptBox.Text = AppSettings.DefaultPrompt;

    private void OpenNote_Click(object sender, RoutedEventArgs e) => OpenPath(NotePathText.Text);

    private void OpenFolder_Click(object sender, RoutedEventArgs e) => OpenPath(_settings.NotesRoot);

    private async Task RefreshPendingJobsAsync(bool showNotification = true)
    {
        if (_services is null)
        {
            return;
        }

        var result = await _services.Worker.RequestAsync<PendingJobsResult>(
            "list_pending_jobs",
            new { });
        PendingJobsBox.Items.Clear();
        _pendingJobs.Clear();
        foreach (var pending in result.Jobs)
        {
            _pendingJobs[pending.JobId] = pending;
            PendingJobsBox.Items.Add(
                new ComboBoxItem
                {
                    Content = $"{pending.CapturedAt.ToLocalTime():yyyy-MM-dd HH:mm:ss} | {pending.Stage} | {pending.JobId}",
                    Tag = pending.JobId,
                });
        }

        PendingJobsPanel.Visibility = result.Jobs.Count == 0
            ? Visibility.Collapsed
            : Visibility.Visible;
        if (PendingJobsBox.Items.Count > 0)
        {
            PendingJobsBox.SelectedIndex = PendingJobsBox.Items.Count - 1;
            if (showNotification)
            {
                ShowMessage(T("PendingRetry"), InfoBarSeverity.Warning);
            }
        }
        else
        {
            _failedJobId = null;
            RetryButton.IsEnabled = false;
            DiscardButton.IsEnabled = false;
        }
    }

    private void PendingJobsBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        _failedJobId = (PendingJobsBox.SelectedItem as ComboBoxItem)?.Tag?.ToString();
        RetryButton.IsEnabled = _failedJobId is not null;
        DiscardButton.IsEnabled = _failedJobId is not null;
    }

    private AppSettings ReadSettings()
    {
        if (!TrySplitOcrUrl(OcrBaseUrlBox.Text, out _, out _))
        {
            throw new InvalidOperationException(T("InvalidOcrUrl"));
        }

        return new()
        {
            NotesRoot = string.IsNullOrWhiteSpace(NotesRootBox.Text) ? null : NotesRootBox.Text,
            UiLanguage = SelectedTag(LanguageBox),
            Hotkey = HotkeyBox.Text,
            OcrMode = SelectedTag(OcrModeBox),
            OcrAuthScheme = SelectedTag(OcrAuthBox),
            SimpleOcrUrl = OcrBaseUrlBox.Text.Trim(),
            ContextOcrUrl = ContextOcrUrlBox.Text.Trim(),
            ContextOcrMode = SelectedTag(ContextOcrModeBox),
            ContextOcrAuthScheme = SelectedTag(ContextOcrAuthBox),
            ContextCaptureDelayMs = checked((int)ContextCaptureDelayBox.Value),
            LlmBaseUrl = LlmBaseUrlBox.Text,
            LlmModel = LlmModelBox.Text,
            LlmPrompt = PromptBox.Text,
            NoteTemplate = TemplateBox.Text,
            MaxOcrCharactersForLlm = checked((int)MaxCharactersBox.Value),
            ScheduleEnabled = ScheduleEnabledSwitch.IsOn,
            ScheduleMode = SelectedTag(ScheduleModeBox),
            GraphClientId = GraphClientIdBox.Text.Trim(),
            ScheduleCommandTemplate = ScheduleCommandBox.Text,
        };
    }

    private bool ValidateSettingsFields()
    {
        if (!TrySplitOcrUrl(OcrBaseUrlBox.Text, out _, out _))
        {
            return ShowValidationError("InvalidOcrUrl", OcrBaseUrlBox);
        }

        if (!TrySplitOcrUrl(ContextOcrUrlBox.Text, out _, out _))
        {
            return ShowValidationError("InvalidContextOcrUrl", ContextOcrUrlBox);
        }

        if (double.IsNaN(ContextCaptureDelayBox.Value)
            || ContextCaptureDelayBox.Value is < 0 or > 5000)
        {
            return ShowValidationError("InvalidCaptureDelay", ContextCaptureDelayBox);
        }

        var scheduleMode = SelectedTag(ScheduleModeBox);
        if (ScheduleEnabledSwitch.IsOn
            && scheduleMode == "Custom"
            && !IsValidScheduleCommand(ScheduleCommandBox.Text))
        {
            return ShowValidationError("InvalidScheduleCommand", ScheduleCommandBox);
        }

        if (!IsHttpUrl(LlmBaseUrlBox.Text))
        {
            return ShowValidationError("InvalidLlmBaseUrl", LlmBaseUrlBox);
        }

        if (string.IsNullOrWhiteSpace(LlmModelBox.Text))
        {
            return ShowValidationError("LlmModelRequired", LlmModelBox);
        }

        if (string.IsNullOrWhiteSpace(TemplateBox.Text))
        {
            return ShowValidationError("TemplateRequired", TemplateBox);
        }

        if (double.IsNaN(MaxCharactersBox.Value))
        {
            return ShowValidationError("SettingsValidationFailed", MaxCharactersBox);
        }

        return true;
    }

    private bool ShowValidationError(string key, Control control)
    {
        ShowMessage(T(key), InfoBarSeverity.Error);
        control.Focus(FocusState.Programmatic);
        return false;
    }

    private static bool IsHttpUrl(string value) =>
        Uri.TryCreate(value, UriKind.Absolute, out var uri)
        && (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps);

    private static bool TrySplitOcrUrl(string value, out string baseUrl, out string endpoint)
    {
        baseUrl = string.Empty;
        endpoint = string.Empty;
        if (!Uri.TryCreate(value, UriKind.Absolute, out var uri)
            || (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps)
            || string.IsNullOrWhiteSpace(uri.Host)
            || uri.AbsolutePath == "/"
            || !string.IsNullOrEmpty(uri.Query)
            || !string.IsNullOrEmpty(uri.Fragment))
        {
            return false;
        }

        baseUrl = uri.GetLeftPart(UriPartial.Authority);
        endpoint = uri.AbsolutePath;
        return true;
    }

    private static bool IsValidScheduleCommand(string value)
    {
        try
        {
            using var document = JsonDocument.Parse(value);
            return document.RootElement.ValueKind == JsonValueKind.Array
                && document.RootElement.GetArrayLength() is >= 1 and <= 32
                && document.RootElement.EnumerateArray().All(
                    item => item.ValueKind == JsonValueKind.String
                        && !string.IsNullOrEmpty(item.GetString()))
                && document.RootElement.EnumerateArray().Any(
                    item => item.GetString()!.Contains("{{message}}", StringComparison.Ordinal))
                && document.RootElement.EnumerateArray().All(
                    item => !item.GetString()!
                        .Replace("{{message}}", string.Empty, StringComparison.Ordinal)
                        .Contains("{{", StringComparison.Ordinal)
                    && !item.GetString()!
                        .Replace("{{message}}", string.Empty, StringComparison.Ordinal)
                        .Contains("}}", StringComparison.Ordinal));
        }
        catch (JsonException)
        {
            return false;
        }
    }

    private void PopulateSettings(AppSettings settings)
    {
        _populatingSettings = true;
        try
        {
            ApplyLanguage(settings.UiLanguage);
            NotesRootBox.Text = settings.NotesRoot ?? string.Empty;
            HotkeyBox.Text = settings.Hotkey;
            var selectedMode = settings.OcrMode == "Custom" ? "Custom" : "PpOcrV6";
            SelectTag(OcrModeBox, selectedMode);
            var customOcr = selectedMode == "Custom";
            OcrBaseUrlBox.Text = customOcr
                ? settings.SimpleOcrUrl
                : "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs";
            var contextMode = settings.ContextOcrMode == "Custom" ? "Custom" : "PaddleOcrVl16";
            SelectTag(ContextOcrModeBox, contextMode);
            ContextOcrUrlBox.Text = contextMode == "Custom"
                ? settings.ContextOcrUrl
                : "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs";
            SelectTag(ContextOcrAuthBox, contextMode == "Custom"
                ? settings.ContextOcrAuthScheme
                : "Bearer");
            ContextCaptureDelayBox.Value = settings.ContextCaptureDelayMs;
            SelectTag(OcrAuthBox, customOcr ? settings.OcrAuthScheme : "Bearer");
            LlmBaseUrlBox.Text = settings.LlmBaseUrl;
            LlmModelBox.Text = settings.LlmModel;
            PromptBox.Text = settings.LlmPrompt;
            TemplateBox.Text = settings.NoteTemplate;
            MaxCharactersBox.Value = settings.MaxOcrCharactersForLlm;
            ScheduleEnabledSwitch.IsOn = settings.ScheduleEnabled;
            SelectTag(ScheduleModeBox, settings.ScheduleMode);
            GraphClientIdBox.Text = settings.GraphClientId;
            ScheduleCommandBox.Text = settings.ScheduleCommandTemplate;
        }
        finally
        {
            _populatingSettings = false;
            UpdateConditionalSettings();
        }
    }

    private void ScheduleEnabledSwitch_Toggled(object sender, RoutedEventArgs e)
    {
        UpdateScheduleSettings();
    }

    private void UpdateScheduleSettings()
    {
        if (GraphSchedulePanel is null || CustomSchedulePanel is null)
        {
            return;
        }

        var enabled = ScheduleEnabledSwitch.IsOn;
        var isGraph = SelectedTag(ScheduleModeBox) != "Custom";
        ScheduleModeBox.IsEnabled = enabled;
        GraphSchedulePanel.Visibility = isGraph ? Visibility.Visible : Visibility.Collapsed;
        CustomSchedulePanel.Visibility = isGraph ? Visibility.Collapsed : Visibility.Visible;
        GraphSchedulePanel.IsHitTestVisible = enabled;
        CustomSchedulePanel.IsHitTestVisible = enabled;
        GraphSchedulePanel.Opacity = enabled ? 1 : 0.55;
        CustomSchedulePanel.Opacity = enabled ? 1 : 0.55;
    }

    private async void GraphSignInButton_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null || !await SaveSettingsAsync())
        {
            return;
        }

        GraphSignInButton.IsEnabled = false;
        GraphSignOutButton.IsEnabled = false;
        GraphDeviceCodePanel.Visibility = Visibility.Collapsed;
        _graphDeviceCode = string.Empty;
        try
        {
            var session = await _services.GraphTodo.StartSignInAsync(
                _settings.GraphClientId,
                "common");
            _graphDeviceCode = session.UserCode;
            GraphDeviceCodeText.Text = UiStrings.Format("GraphDeviceCode", session.UserCode);
            GraphDeviceCodePanel.Visibility = Visibility.Visible;
            GraphLoginStatusText.Text = T("GraphWaitingForSignIn");
            _ = await Launcher.LaunchUriAsync(session.VerificationUriComplete ?? session.VerificationUri);
            await _services.GraphTodo.CompleteSignInAsync(session);
            _graphSignedIn = true;
            UpdateGraphStatusText();
            ShowMessage(T("GraphSignInSucceeded"), InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
        finally
        {
            GraphDeviceCodePanel.Visibility = Visibility.Collapsed;
            _graphDeviceCode = string.Empty;
            GraphSignInButton.IsEnabled = true;
            GraphSignOutButton.IsEnabled = true;
        }
    }

    private void CopyGraphDeviceCodeButton_Click(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrWhiteSpace(_graphDeviceCode))
        {
            return;
        }

        var package = new DataPackage();
        package.SetText(_graphDeviceCode);
        Clipboard.SetContent(package);
        Clipboard.Flush();
        ShowMessage(T("GraphDeviceCodeCopied"), InfoBarSeverity.Success);
    }

    private async void GraphSignOutButton_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null)
        {
            return;
        }

        try
        {
            await _services.GraphTodo.SignOutAsync();
            _graphSignedIn = false;
            UpdateGraphStatusText();
            ShowMessage(T("GraphSignedOutMessage"), InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
    }

    private async void TestGraphScheduleButton_Click(object sender, RoutedEventArgs e)
    {
        if (_services is null || !await SaveSettingsAsync())
        {
            return;
        }

        TestGraphScheduleButton.IsEnabled = false;
        try
        {
            await _services.GraphTodo.CreateTaskAsync(
                $"test-{Guid.NewGuid():N}",
                _settings.GraphClientId,
                "common",
                "\u6d4b\u8bd5\u4fe1\u606f");
            ShowMessage(T("ScheduleTestSucceeded"), InfoBarSeverity.Success);
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
        finally
        {
            TestGraphScheduleButton.IsEnabled = true;
        }
    }

    private async Task RefreshGraphStatusAsync()
    {
        if (_services is null || GraphClientIdBox is null)
        {
            return;
        }

        var clientId = GraphClientIdBox.Text.Trim();
        if (!Guid.TryParse(clientId, out _))
        {
            _graphSignedIn = false;
            UpdateGraphStatusText();
            return;
        }

        try
        {
            _graphSignedIn = await _services.GraphTodo.IsSignedInAsync(
                clientId,
                "common");
            UpdateGraphStatusText();
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
    }

    private void UpdateGraphStatusText()
    {
        if (GraphLoginStatusText is null || GraphClientIdBox is null)
        {
            return;
        }

        GraphLoginStatusText.Text = T(string.IsNullOrWhiteSpace(GraphClientIdBox.Text)
            ? "GraphNotConfigured"
            : _graphSignedIn ? "GraphSignedIn" : "GraphSignedOut");
    }

    private void RegisterHotkey(string gesture)
    {
        if (_services is null)
        {
            return;
        }

        var result = _services.Hotkey.TryRegister(gesture);
        if (!result.Success)
        {
            ShowMessage(T(result.ErrorKey ?? "InvalidShortcut"), InfoBarSeverity.Error);
        }
    }

    private void Hotkey_Pressed(object? sender, EventArgs e) =>
        DispatcherQueue.TryEnqueue(async () => await StartCaptureAsync(restoreWindow: true));

    private void UpdateProgress(string? stage)
    {
        var accent = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources["AccentTextFillColorPrimaryBrush"];
        if (stage is "Captured" or "ImageSaved" or "OcrCompleted" or "TextSaved" or "LlmCompleted" or "NoteAppended")
        {
            CapturedIcon.Foreground = accent;
            CaptureProgressBar.Value = Math.Max(CaptureProgressBar.Value, 1);
        }
        if (stage is "OcrCompleted" or "TextSaved" or "LlmCompleted" or "NoteAppended")
        {
            OcrIcon.Foreground = accent;
            CaptureProgressBar.Value = Math.Max(CaptureProgressBar.Value, 2);
        }
        if (stage is "LlmCompleted" or "NoteAppended")
        {
            SummaryIcon.Foreground = accent;
            CaptureProgressBar.Value = Math.Max(CaptureProgressBar.Value, 3);
        }
        if (stage == "NoteAppended")
        {
            SavedIcon.Foreground = accent;
            CaptureProgressBar.Value = 4;
        }
    }

    private void ResetProgress()
    {
        CapturedIcon.ClearValue(ForegroundProperty);
        OcrIcon.ClearValue(ForegroundProperty);
        SummaryIcon.ClearValue(ForegroundProperty);
        SavedIcon.ClearValue(ForegroundProperty);
        CaptureProgressBar.Value = 0;
    }

    private void UpdateElapsed() =>
        ElapsedText.Text = $"{T("Elapsed")} {_elapsed.Elapsed:mm\\:ss}";

    private void ApplyLanguage(string language)
    {
        _applyingLanguage = true;
        try
        {
            UiStrings.SetLanguage(language);
            SelectTag(LanguageBox, UiStrings.CurrentLanguage);

            CapturePageTitle.Text = T("CaptureTitle");
            SettingsPageTitle.Text = T("SettingsTitle");
            AutomationProperties.SetName(OpenSettingsButton, T("NavigationSettings"));
            ToolTipService.SetToolTip(OpenSettingsButton, T("NavigationSettings"));
            AutomationProperties.SetName(BackToCaptureButton, T("NavigationCapture"));
            ToolTipService.SetToolTip(BackToCaptureButton, T("NavigationCapture"));
            CaptureButtonText.Text = T("Capture");
            AutomationProperties.SetName(CaptureButton, T("Capture"));
            ToolTipService.SetToolTip(CaptureButton, T("Capture"));
            AutomationProperties.SetName(CancelButton, T("CancelCapture"));
            ToolTipService.SetToolTip(CancelButton, T("CancelCapture"));
            CapturedLabel.Text = T("Captured");
            OcrProgressLabel.Text = T("OcrCompleted");
            SummaryProgressLabel.Text = T("Summarized");
            SavedProgressLabel.Text = T("Saved");
            AutomationProperties.SetName(CaptureProgressBar, T("CaptureProgress"));
            LastResultTitle.Text = T("LastResult");
            if (string.IsNullOrWhiteSpace(ScreenshotPathText.Text)
                && string.IsNullOrWhiteSpace(OcrPathText.Text)
                && string.IsNullOrWhiteSpace(NotePathText.Text))
            {
                SummaryText.Text = T("NoResult");
            }
            ScreenshotLabel.Text = T("Screenshot");
            OcrTextLabel.Text = T("OcrText");
            DailyNoteLabel.Text = T("DailyNote");
            ScheduleResultLabel.Text = T("ScheduleResult");
            UpdateScheduleResult();
            OpenNoteButtonText.Text = T("OpenNote");
            OpenFolderButtonText.Text = T("OpenFolder");
            RetryButtonText.Text = T("Retry");
            DiscardButton.Content = T("Discard");
            PendingJobsTitle.Text = T("IncompleteCaptures");
            AutomationProperties.SetName(PendingJobsBox, T("IncompleteCaptures"));

            GeneralSettingsSectionTitle.Text = T("GeneralSettings");
            LanguageBox.Header = T("Language");
            NotesRootLabel.Text = T("NotesRoot");
            NotesRootBox.PlaceholderText = T("ChooseNotesDirectory");
            NotesRootDescription.Text = T("NotesRootDescription");
            AutomationProperties.SetName(ChooseFolderButton, T("ChooseNotesDirectory"));
            ToolTipService.SetToolTip(ChooseFolderButton, T("ChooseNotesDirectory"));
            GlobalShortcutLabel.Text = T("GlobalShortcut");
            HotkeyBox.PlaceholderText = T("PressShortcut");
            AutomationProperties.SetName(HotkeyBox, T("GlobalShortcut"));

            OcrSectionTitle.Text = T("TextRecognition");
            SelectedOcrSectionTitle.Text = T("SelectedOcrSection");
            ContextOcrSectionTitle.Text = T("ContextOcrSection");
            OcrModeBox.Header = T("SelectedOcrModel");
            CustomOcrItem.Content = T("Custom");
            OcrBaseUrlBox.Header = T("SelectedOcrUrl");
            ContextOcrUrlBox.Header = T("ContextOcrUrl");
            ContextCaptureDelayBox.Header = T("CaptureDelay");
            OcrAuthBox.Header = T("Authentication");
            TokenAuthItem.Content = T("TokenHeader");
            ApiKeyAuthItem.Content = T("ApiKeyHeader");
            NoAuthItem.Content = T("NoAuthentication");
            OcrKeyBox.Header = T("ApiKey");
            OcrKeyBox.PlaceholderText = T("KeepSavedKey");
            TestOcrButton.Content = T("TestSelectedOcr");
            ContextOcrModeBox.Header = T("ContextOcrModel");
            ContextCustomOcrItem.Content = T("Custom");
            ContextOcrAuthBox.Header = T("Authentication");
            ContextTokenAuthItem.Content = T("TokenHeader");
            ContextApiKeyAuthItem.Content = T("ApiKeyHeader");
            ContextNoAuthItem.Content = T("NoAuthentication");
            ContextOcrKeyBox.Header = T("ApiKey");
            ContextOcrKeyBox.PlaceholderText = T("KeepSavedKey");
            TestContextOcrButton.Content = T("TestContextOcr");

            SummaryProviderSectionTitle.Text = T("SummaryProvider");
            LlmBaseUrlBox.Header = T("BaseUrl");
            LlmBaseUrlDescription.Text = T("BaseUrlDescription");
            LlmModelBox.Header = T("ModelId");
            LlmKeyBox.Header = T("ApiKey");
            LlmKeyBox.PlaceholderText = T("KeepSavedKey");
            MaxCharactersBox.Header = T("MaxCharacters");
            TestLlmButton.Content = T("TestLlm");

            ScheduleSectionTitle.Text = T("ScheduleSection");
            ScheduleEnabledSwitch.Header = T("ScheduleEnabled");
            ScheduleModeBox.Header = T("ScheduleMode");
            GraphScheduleItem.Content = T("MicrosoftGraph");
            CustomScheduleItem.Content = T("CustomCommand");
            GraphClientIdBox.Header = T("GraphClientId");
            GraphConfigurationDescription.Text = T("GraphConfigurationDescription");
            GraphSignInButton.Content = T("GraphSignIn");
            GraphSignOutButton.Content = T("GraphSignOut");
            TestGraphScheduleButton.Content = T("TestSchedule");
            AutomationProperties.SetName(CopyGraphDeviceCodeButton, T("CopyDeviceCode"));
            ToolTipService.SetToolTip(CopyGraphDeviceCodeButton, T("CopyDeviceCode"));
            UpdateGraphStatusText();
            ScheduleCommandBox.Header = T("ScheduleCommand");
            ScheduleCommandDescription.Text = T("ScheduleCommandDescription");

            TemplateSectionTitle.Text = T("TemplateSection");
            SystemPromptLabel.Text = T("SystemPrompt");
            NoteTemplateLabel.Text = T("NoteTemplate");
            TemplateVariablesText.Text = T("TemplateVariables");
            PreviewLabel.Text = T("Preview");
            RefreshPreviewButton.Content = T("RefreshPreview");
            RestorePromptButton.Content = T("RestoreDefaultPrompt");
            RestoreTemplateButton.Content = T("RestoreDefaultTemplate");
            ResetSettingsButtonText.Text = T("ResetSettings");
            AutomationProperties.SetName(ResetSettingsButton, T("ResetSettings"));
            SaveSettingsButtonText.Text = T("SaveSettings");
            AutomationProperties.SetName(SaveSettingsButton, T("SaveSettings"));

            SetStatus(_statusKey);
            UpdateElapsed();
            UpdateSecretStatus();
            MessageBar.IsOpen = false;
        }
        finally
        {
            _applyingLanguage = false;
        }
    }

    private void SetStatus(string key)
    {
        _statusKey = key;
        StatusText.Text = T(key);
    }

    private void UpdateSecretStatus()
    {
        OcrKeyStatusText.Text = T(_ocrKeyConfigured ? "Configured" : "NotConfigured");
        ContextOcrKeyStatusText.Text = T(_contextOcrKeyConfigured ? "Configured" : "NotConfigured");
        LlmKeyStatusText.Text = T(_llmKeyConfigured ? "Configured" : "NotConfigured");
    }

    private void UpdateScheduleResult() =>
        ScheduleResultText.Text = string.IsNullOrWhiteSpace(_lastScheduleMessage)
            ? T("NoSchedule")
            : _lastScheduleMessage;

    private static string T(string key) => UiStrings.Get(key);

    private void ShowError(Exception exception) =>
        ShowMessage(LocalizeException(exception), InfoBarSeverity.Error);

    private static string LocalizeException(Exception exception)
    {
        if (UiStrings.IsCurrentLanguageValue(exception.Message))
        {
            return exception.Message;
        }

        if (exception is WorkerOperationException workerException)
        {
            return T(workerException.Code switch
            {
                "validation_error" or "invalid_request" => "SettingsValidationFailed",
                "file_not_found" => "FileNotFoundError",
                "access_denied" => "AccessDeniedError",
                "worker_exit" => "WorkerUnavailableError",
                "malformed_response" or "protocol_violation" or "message_too_large" =>
                    "WorkerResponseInvalid",
                _ => "OperationFailed",
            });
        }

        if (exception is GraphTodoException graphException)
        {
            var messageKey = graphException.Code switch
            {
                "graph_client_id_invalid" => "InvalidGraphClientId",
                "graph_not_signed_in" => "GraphNotSignedInError",
                "graph_authorization_declined" => "GraphAuthorizationDeclined",
                "graph_device_code_expired" => "GraphDeviceCodeExpired",
                "graph_sign_in_expired" => "GraphSignInExpired",
                "graph_permission_denied" => "GraphPermissionDenied",
                "graph_rate_limited" => "GraphRateLimited",
                "graph_no_task_list" => "GraphNoTaskList",
                _ => "GraphRequestFailed",
            };
            if (graphException.HttpStatusCode is not int statusCode)
            {
                return T(messageKey);
            }

            var operation = T(graphException.Operation switch
            {
                "list_tasks" => "GraphOperationListTasks",
                "create_task" => "GraphOperationCreateTask",
                _ => "GraphOperationUnknown",
            });
            return string.IsNullOrWhiteSpace(graphException.RemoteErrorCode)
                ? UiStrings.Format("GraphRequestDiagnosticWithoutCode", operation, statusCode)
                : UiStrings.Format(
                    "GraphRequestDiagnostic",
                    operation,
                    statusCode,
                    graphException.RemoteErrorCode);
        }

        return exception switch
        {
            OperationCanceledException => T("CaptureCancelledMessage"),
            UnauthorizedAccessException => T("AccessDeniedError"),
            FileNotFoundException or DirectoryNotFoundException => T("FileNotFoundError"),
            Win32Exception => T("CredentialOperationFailed"),
            IOException => T("FileOperationFailed"),
            JsonException => T("WorkerResponseInvalid"),
            ArgumentException or FormatException or OverflowException => T("SettingsValidationFailed"),
            _ => T("UnexpectedError"),
        };
    }

    private void ShowMessage(string message, InfoBarSeverity severity)
    {
        MessageBar.Message = message;
        MessageBar.Severity = severity;
        MessageBar.IsOpen = true;
    }

    private string SelectedOcrDisplayName() => _settings.OcrMode switch
    {
        "PaddleOcrVl16" => "PaddleOCR-VL-1.6",
        "Custom" => "Custom",
        _ => "PP-OCRv6",
    };

    private static void AddModifierIfDown(List<string> modifiers, VirtualKey key, string label)
    {
        if (IsKeyDown(key))
        {
            modifiers.Add(label);
        }
    }

    private static bool IsKeyDown(VirtualKey key) =>
        (InputKeyboardSource.GetKeyStateForCurrentThread(key) & CoreVirtualKeyStates.Down) != 0;

    private static string? FormatShortcutKey(VirtualKey key)
    {
        var value = (int)key;
        if (value is >= (int)VirtualKey.A and <= (int)VirtualKey.Z)
        {
            return ((char)value).ToString();
        }

        if (value is >= (int)VirtualKey.Number0 and <= (int)VirtualKey.Number9)
        {
            return ((char)value).ToString();
        }

        return value is >= (int)VirtualKey.F1 and <= (int)VirtualKey.F24
            ? key.ToString()
            : null;
    }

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
                stream.Flush(flushToDisk: true);
            }

            File.Move(temporary, path, overwrite: false);
        }
        finally
        {
            File.Delete(temporary);
        }
    }

    private async Task RefreshSecretStatusAsync()
    {
        if (_services is null)
        {
            return;
        }

        var ocrKey = await _services.Secrets.GetAsync("ocr-api-key");
        var contextOcrKey = await _services.Secrets.GetAsync("context-ocr-api-key");
        if (contextOcrKey is null && ocrKey is not null)
        {
            await _services.Secrets.SetAsync("context-ocr-api-key", ocrKey);
            contextOcrKey = ocrKey;
        }

        _ocrKeyConfigured = ocrKey is not null;
        _contextOcrKeyConfigured = contextOcrKey is not null;
        _llmKeyConfigured = await _services.Secrets.GetAsync("llm-api-key") is not null;
        UpdateSecretStatus();
    }

    private void OpenPath(string? path)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            return;
        }

        try
        {
            Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
        }
        catch (Exception exception)
        {
            ShowError(exception);
        }
    }

    private sealed record SaveResult(bool Saved);
    private sealed record DiscardResult(bool Discarded);
    private sealed record PreviewResult(string Preview);
    private sealed record ProviderTestResult(
        [property: System.Text.Json.Serialization.JsonPropertyName("duration_ms")] int DurationMs,
        [property: System.Text.Json.Serialization.JsonPropertyName("character_count")] int CharacterCount);
    private sealed record PendingJobSummary(
        [property: System.Text.Json.Serialization.JsonPropertyName("job_id")] string JobId,
        [property: System.Text.Json.Serialization.JsonPropertyName("captured_at")] DateTimeOffset CapturedAt,
        string Stage,
        [property: System.Text.Json.Serialization.JsonPropertyName("ocr_model")] string OcrModel,
        [property: System.Text.Json.Serialization.JsonPropertyName("llm_model")] string LlmModel);
    private sealed record PendingJobsResult(IReadOnlyList<PendingJobSummary> Jobs);
}
