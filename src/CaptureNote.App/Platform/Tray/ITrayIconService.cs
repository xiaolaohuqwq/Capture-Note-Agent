namespace CaptureNote_App.Platform.Tray;

public interface ITrayIconService : IDisposable
{
    event EventHandler? OpenRequested;

    event EventHandler? CaptureRequested;

    event EventHandler? ExitRequested;
}

