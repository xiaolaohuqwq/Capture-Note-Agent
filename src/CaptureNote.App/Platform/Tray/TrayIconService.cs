using System.Runtime.InteropServices;
using CaptureNote_App.Services;

namespace CaptureNote_App.Platform.Tray;

public sealed class TrayIconService : ITrayIconService
{
    private const uint CallbackMessage = 0x8000 + 42;
    private const uint LeftButtonUp = 0x0202;
    private const uint RightButtonUp = 0x0205;
    private const uint NimAdd = 0;
    private const uint NimDelete = 2;
    private const uint NifMessage = 1;
    private const uint NifIcon = 2;
    private const uint NifTip = 4;
    private const nuint SubclassId = 0x434E02;
    private const uint ImageIcon = 1;
    private const uint LoadFromFile = 0x0010;
    private const uint TpmReturnCommand = 0x0100;
    private readonly nint _windowHandle;
    private readonly SubclassProcedure _procedure;
    private readonly nint _icon;
    private GCHandle _procedureHandle;
    private NotifyIconData _data;

    public TrayIconService(nint windowHandle, string iconPath)
    {
        _windowHandle = windowHandle;
        _procedure = WindowProcedure;
        _procedureHandle = GCHandle.Alloc(_procedure);
        _icon = LoadImage(0, iconPath, ImageIcon, 0, 0, LoadFromFile);
        if (_icon == 0)
        {
            _procedureHandle.Free();
            throw new InvalidOperationException("Could not load the CaptureNote tray icon.");
        }

        if (!SetWindowSubclass(_windowHandle, _procedure, SubclassId, 0))
        {
            DestroyIcon(_icon);
            _procedureHandle.Free();
            throw new InvalidOperationException("Could not attach the tray icon listener.");
        }

        _data = new NotifyIconData
        {
            Size = (uint)Marshal.SizeOf<NotifyIconData>(),
            Window = _windowHandle,
            Id = 1,
            Flags = NifMessage | NifIcon | NifTip,
            CallbackMessage = CallbackMessage,
            Icon = _icon,
            Tip = "CaptureNote",
        };
        if (!ShellNotifyIcon(NimAdd, ref _data))
        {
            Dispose();
            throw new InvalidOperationException("Could not add the CaptureNote tray icon.");
        }
    }

    public event EventHandler? OpenRequested;

    public event EventHandler? CaptureRequested;

    public event EventHandler? ExitRequested;

    public void Dispose()
    {
        if (_data.Size != 0)
        {
            ShellNotifyIcon(NimDelete, ref _data);
            _data.Size = 0;
        }

        RemoveWindowSubclass(_windowHandle, _procedure, SubclassId);
        if (_procedureHandle.IsAllocated)
        {
            _procedureHandle.Free();
        }
        if (_icon != 0)
        {
            DestroyIcon(_icon);
        }
    }

    private nint WindowProcedure(
        nint window,
        uint message,
        nuint wParam,
        nint lParam,
        nuint subclassId,
        nuint referenceData)
    {
        if (message == CallbackMessage)
        {
            var mouseMessage = unchecked((uint)lParam.ToInt64());
            if (mouseMessage == LeftButtonUp)
            {
                OpenRequested?.Invoke(this, EventArgs.Empty);
            }
            else if (mouseMessage == RightButtonUp)
            {
                ShowMenu();
            }

            return 0;
        }

        return DefSubclassProc(window, message, wParam, lParam);
    }

    private void ShowMenu()
    {
        var menu = CreatePopupMenu();
        if (menu == 0)
        {
            return;
        }

        try
        {
            AppendMenu(menu, 0, 1, UiStrings.Get("TrayOpen"));
            AppendMenu(menu, 0, 2, UiStrings.Get("TrayCapture"));
            AppendMenu(menu, 0x0800, 0, null);
            AppendMenu(menu, 0, 3, UiStrings.Get("TrayExit"));
            GetCursorPos(out var point);
            SetForegroundWindow(_windowHandle);
            var command = TrackPopupMenu(
                menu,
                TpmReturnCommand,
                point.X,
                point.Y,
                0,
                _windowHandle,
                0);
            if (command == 1)
            {
                OpenRequested?.Invoke(this, EventArgs.Empty);
            }
            else if (command == 2)
            {
                CaptureRequested?.Invoke(this, EventArgs.Empty);
            }
            else if (command == 3)
            {
                ExitRequested?.Invoke(this, EventArgs.Empty);
            }
        }
        finally
        {
            DestroyMenu(menu);
        }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct NotifyIconData
    {
        public uint Size;
        public nint Window;
        public uint Id;
        public uint Flags;
        public uint CallbackMessage;
        public nint Icon;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)]
        public string Tip;
        public uint State;
        public uint StateMask;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)]
        public string Info;
        public uint TimeoutOrVersion;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)]
        public string InfoTitle;
        public uint InfoFlags;
        public Guid Item;
        public nint BalloonIcon;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Point
    {
        public int X;
        public int Y;
    }

    private delegate nint SubclassProcedure(
        nint window,
        uint message,
        nuint wParam,
        nint lParam,
        nuint subclassId,
        nuint referenceData);

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool ShellNotifyIcon(uint message, ref NotifyIconData data);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern nint LoadImage(
        nint instance,
        string name,
        uint type,
        int width,
        int height,
        uint load);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DestroyIcon(nint icon);

    [DllImport("user32.dll")]
    private static extern nint CreatePopupMenu();

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool AppendMenu(nint menu, uint flags, nuint id, string? text);

    [DllImport("user32.dll")]
    private static extern uint TrackPopupMenu(
        nint menu,
        uint flags,
        int x,
        int y,
        int reserved,
        nint window,
        nint rectangle);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DestroyMenu(nint menu);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetCursorPos(out Point point);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetForegroundWindow(nint window);

    [DllImport("comctl32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetWindowSubclass(
        nint window,
        SubclassProcedure procedure,
        nuint subclassId,
        nuint referenceData);

    [DllImport("comctl32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool RemoveWindowSubclass(
        nint window,
        SubclassProcedure procedure,
        nuint subclassId);

    [DllImport("comctl32.dll")]
    private static extern nint DefSubclassProc(nint window, uint message, nuint wParam, nint lParam);
}
