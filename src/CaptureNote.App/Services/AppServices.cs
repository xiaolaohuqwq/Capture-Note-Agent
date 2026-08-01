using CaptureNote.Host.Graph;
using CaptureNote.Host.Settings;
using CaptureNote.Host.Worker;
using CaptureNote_App.Platform.Hotkeys;
using CaptureNote_App.Platform.ScreenCapture;

namespace CaptureNote_App.Services;

public sealed record AppServices(
    IWorkerClient Worker,
    IScreenCaptureService ScreenCapture,
    ISecretStore Secrets,
    IMicrosoftGraphTodoService GraphTodo,
    IGlobalHotkeyService Hotkey,
    nint WindowHandle,
    Action MinimizeWindow,
    Action ShowWindow);
