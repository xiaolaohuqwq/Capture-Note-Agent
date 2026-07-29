using CaptureNote.Host.Worker;
using CaptureNote_App.Platform.Hotkeys;
using CaptureNote_App.Platform.ScreenCapture;
using CaptureNote_App.Platform.Secrets;

namespace CaptureNote_App.Services;

public sealed record AppServices(
    IWorkerClient Worker,
    IScreenCaptureService ScreenCapture,
    ISecretStore Secrets,
    IGlobalHotkeyService Hotkey,
    nint WindowHandle,
    Action HideWindow,
    Action ShowWindow);

