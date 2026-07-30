using CaptureNote.Host.Worker;
using CaptureNote_App.Platform.Hotkeys;
using CaptureNote_App.Platform.ScreenCapture;
using CaptureNote_App.Platform.Secrets;
using CaptureNote_App.Platform.Tray;
using CaptureNote_App.Services;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Windows.Graphics;
using WinRT.Interop;

namespace CaptureNote_App;

public sealed partial class MainWindow : Window
{
    private JsonlWorkerClient? _worker;
    private GlobalHotkeyService? _hotkey;
    private TrayIconService? _tray;
    private bool _isExiting;

    public MainWindow()
    {
        InitializeComponent();
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(AppTitleBar);
        AppWindow.SetIcon("Assets/AppIcon.ico");
        SetInitialWindowBounds();
        AppWindow.Closing += AppWindow_Closing;
        RootFrame.Navigate(typeof(MainPage));
    }

    private void SetInitialWindowBounds()
    {
        var displayArea = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Primary);
        if (displayArea is null)
        {
            return;
        }

        var workArea = displayArea.WorkArea;
        var width = Math.Min(1100, workArea.Width);
        var height = Math.Min(760, workArea.Height);
        AppWindow.MoveAndResize(new RectInt32(
            workArea.X + ((workArea.Width - width) / 2),
            workArea.Y + ((workArea.Height - height) / 2),
            width,
            height));
    }

    public async Task InitializePlatformAsync()
    {
        var handle = WindowNative.GetWindowHandle(this);
        _hotkey = new GlobalHotkeyService(handle);
        _worker = new JsonlWorkerClient(CreateWorkerOptions());
        var services = new AppServices(
            _worker,
            new WindowsScreenCaptureService(),
            new WindowsCredentialManagerSecretStore(),
            _hotkey,
            handle,
            AppWindow.Hide,
            ShowAndActivate);
        if (RootFrame.Content is MainPage page)
        {
            await page.InitializeAsync(services);
        }

        var iconPath = Path.Combine(AppContext.BaseDirectory, "Assets", "AppIcon.ico");
        _tray = new TrayIconService(handle, iconPath);
        _tray.OpenRequested += (_, _) => DispatcherQueue.TryEnqueue(ShowAndActivate);
        _tray.CaptureRequested += (_, _) => DispatcherQueue.TryEnqueue(
            async () =>
            {
                if (RootFrame.Content is MainPage currentPage)
                {
                    await currentPage.StartCaptureFromTrayAsync();
                }
            });
        _tray.ExitRequested += (_, _) => DispatcherQueue.TryEnqueue(ExitAsync);
    }

    public void ShowAndActivate()
    {
        AppWindow.Show();
        Activate();
    }

    public async void ExitAsync()
    {
        if (_isExiting)
        {
            return;
        }

        _isExiting = true;
        _tray?.Dispose();
        _tray = null;
        _hotkey?.Dispose();
        _hotkey = null;
        if (_worker is not null)
        {
            await _worker.DisposeAsync();
            _worker = null;
        }

        Close();
        Application.Current.Exit();
    }

    private void AppWindow_Closing(AppWindow sender, AppWindowClosingEventArgs args)
    {
        if (!_isExiting)
        {
            args.Cancel = true;
            sender.Hide();
        }
    }

    private static WorkerClientOptions CreateWorkerOptions()
    {
        var packaged = Path.Combine(
            AppContext.BaseDirectory,
            "worker",
            "capturenote-worker.exe");
        if (File.Exists(packaged))
        {
            return WorkerClientOptions.Packaged(packaged);
        }

        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null && !File.Exists(Path.Combine(directory.FullName, "CaptureNote.slnx")))
        {
            directory = directory.Parent;
        }

        return directory is null
            ? throw new DirectoryNotFoundException("Could not locate the development worker.")
            : WorkerClientOptions.Development(directory.FullName);
    }
}
