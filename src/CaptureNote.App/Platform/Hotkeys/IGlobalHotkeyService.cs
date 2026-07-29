namespace CaptureNote_App.Platform.Hotkeys;

public sealed record HotkeyRegistrationResult(bool Success, string? Error = null);

public interface IGlobalHotkeyService : IDisposable
{
    event EventHandler? Pressed;

    HotkeyRegistrationResult TryRegister(string gesture);

    void Unregister();
}

