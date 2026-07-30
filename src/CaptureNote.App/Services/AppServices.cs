using CaptureNote.Host.Worker;
using CaptureNote.Host.Settings;
using CaptureNote_App.Platform.Hotkeys;
using CaptureNote_App.Platform.ScreenCapture;

namespace CaptureNote_App.Services;

public sealed record AppServices(
    IWorkerClient Worker,
    IScreenCaptureService ScreenCapture,
    ISecretStore Secrets,
    IGlobalHotkeyService Hotkey,
    nint WindowHandle,
    Action MinimizeWindow,
    Action ShowWindow);
