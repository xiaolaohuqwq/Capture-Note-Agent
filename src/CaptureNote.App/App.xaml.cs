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
