using System.Runtime.InteropServices;
using System.Text;

namespace CaptureNote_App.Platform.Windowing;

internal static class ExistingWindowActivator
{
    private const int RestoreWindow = 9;

    public static bool TryActivate(uint processId)
    {
        nint matchingWindow = 0;
        EnumWindows(
            (window, _) =>
            {
                GetWindowThreadProcessId(window, out var ownerProcessId);
                if (ownerProcessId != processId)
                {
                    return true;
                }

                var className = new StringBuilder(64);
                GetClassName(window, className, className.Capacity);
                if (!string.Equals(
                    className.ToString(),
                    "WinUIDesktopWin32WindowClass",
                    StringComparison.Ordinal))
                {
                    return true;
                }

                matchingWindow = window;
                return false;
            },
            0);

        if (matchingWindow == 0)
        {
            return false;
        }

        ShowWindow(matchingWindow, RestoreWindow);
        return SetForegroundWindow(matchingWindow);
    }

    private delegate bool EnumWindowsProcedure(nint window, nint parameter);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool EnumWindows(EnumWindowsProcedure callback, nint parameter);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetClassName(nint window, StringBuilder className, int maximumCount);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(nint window, out uint processId);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool ShowWindow(nint window, int command);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetForegroundWindow(nint window);
}
