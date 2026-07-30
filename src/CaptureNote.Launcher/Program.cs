using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("CaptureNoteAgent")]
[assembly: AssemblyProduct("CaptureNoteAgent")]

internal static class Program
{
    private const uint ErrorIcon = 0x00000010;

    [STAThread]
    private static int Main()
    {
        var launcherPath = Process.GetCurrentProcess().MainModule.FileName;
        var launcherDirectory = Path.GetDirectoryName(launcherPath);
        var appDirectory = Path.Combine(launcherDirectory, "app");
        var appPath = Path.Combine(appDirectory, "CaptureNoteAgent.App.exe");

        if (!File.Exists(appPath))
        {
            ShowError("CaptureNoteAgent files are incomplete. Keep CaptureNoteAgent.exe next to the app folder.");
            return 2;
        }

        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = appPath,
                WorkingDirectory = appDirectory,
                UseShellExecute = true,
            });
            return 0;
        }
        catch (Exception exception)
        {
            ShowError("CaptureNoteAgent could not be started.\n\n" + exception.Message);
            return 1;
        }
    }

    private static void ShowError(string message)
    {
        MessageBox(IntPtr.Zero, message, "CaptureNoteAgent", ErrorIcon);
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBox(IntPtr window, string text, string caption, uint type);
}
