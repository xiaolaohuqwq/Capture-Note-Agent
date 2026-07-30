using CaptureNote_App.Platform.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.Windows.AppLifecycle;

namespace CaptureNote_App;

public partial class App : Application
{
    private MainWindow? _window;
    private AppInstance? _instance;

    public App()
    {
        InitializeComponent();
        UnhandledException += (_, eventArgs) => TryWriteCrashLog(eventArgs.Exception);
    }

    private static void TryWriteCrashLog(Exception exception)
    {
        try
        {
            var logDirectory = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "CaptureNote",
                "logs");
            Directory.CreateDirectory(logDirectory);
            File.AppendAllText(
                Path.Combine(logDirectory, "startup-crash.log"),
                $"{DateTimeOffset.Now:O}{Environment.NewLine}{exception}{Environment.NewLine}{Environment.NewLine}");
        }
        catch
        {
            // Preserve the original unhandled exception if diagnostics cannot be written.
        }
    }

    protected override async void OnLaunched(LaunchActivatedEventArgs args)
    {
        var current = AppInstance.GetCurrent();
        _instance = AppInstance.FindOrRegisterForKey("CaptureNote.Main");
        if (!_instance.IsCurrent)
        {
            var primaryProcessId = unchecked((uint)_instance.ProcessId);
            await _instance.RedirectActivationToAsync(current.GetActivatedEventArgs());
            ExistingWindowActivator.TryActivate(primaryProcessId);
            Exit();
            return;
        }

        _window = new MainWindow();
        _instance.Activated += (_, _) =>
            _window.DispatcherQueue.TryEnqueue(_window.ShowAndActivate);
        _window.Activate();
        await _window.InitializePlatformAsync();
    }
}
