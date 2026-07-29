using System.Runtime.InteropServices;

namespace CaptureNote_App.Platform.Hotkeys;

public sealed partial class GlobalHotkeyService : IGlobalHotkeyService
{
    private const uint WmHotkey = 0x0312;
    private const nuint SubclassId = 0x434E01;
    private readonly nint _windowHandle;
    private readonly SubclassProcedure _procedure;
    private int _registeredId;
    private int _nextId = 10_000;
    private string? _registeredGesture;

    public GlobalHotkeyService(nint windowHandle)
    {
        _windowHandle = windowHandle;
        _procedure = WindowProcedure;
        if (!SetWindowSubclass(_windowHandle, _procedure, SubclassId, 0))
        {
            throw new InvalidOperationException("Could not attach the global hotkey listener.");
        }
    }

    public event EventHandler? Pressed;

    public HotkeyRegistrationResult TryRegister(string gesture)
    {
        if (!TryParse(gesture, out var modifiers, out var virtualKey, out var error))
        {
            return new(false, error);
        }

        var normalizedGesture = $"{modifiers}:{virtualKey}";
        if (string.Equals(_registeredGesture, normalizedGesture, StringComparison.Ordinal))
        {
            return new(true);
        }

        var candidate = Interlocked.Increment(ref _nextId);
        if (!RegisterHotKey(_windowHandle, candidate, modifiers, virtualKey))
        {
            return new(false, "This shortcut is reserved or already used by another application.");
        }

        var previous = Interlocked.Exchange(ref _registeredId, candidate);
        _registeredGesture = normalizedGesture;
        if (previous != 0)
        {
            UnregisterHotKey(_windowHandle, previous);
        }

        return new(true);
    }

    public void Unregister()
    {
        var current = Interlocked.Exchange(ref _registeredId, 0);
        _registeredGesture = null;
        if (current != 0)
        {
            UnregisterHotKey(_windowHandle, current);
        }
    }

    public void Dispose()
    {
        Unregister();
        RemoveWindowSubclass(_windowHandle, _procedure, SubclassId);
    }

    private nint WindowProcedure(
        nint window,
        uint message,
        nuint wParam,
        nint lParam,
        nuint subclassId,
        nuint referenceData)
    {
        if (message == WmHotkey && unchecked((int)wParam) == _registeredId)
        {
            Pressed?.Invoke(this, EventArgs.Empty);
            return 0;
        }

        return DefSubclassProc(window, message, wParam, lParam);
    }

    private static bool TryParse(
        string gesture,
        out uint modifiers,
        out uint virtualKey,
        out string? error)
    {
        modifiers = 0;
        virtualKey = 0;
        error = null;
        var parts = gesture.Split('+', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        foreach (var part in parts)
        {
            switch (part.ToUpperInvariant())
            {
                case "CTRL": modifiers |= 0x0002; break;
                case "ALT": modifiers |= 0x0001; break;
                case "SHIFT": modifiers |= 0x0004; break;
                case "WIN": modifiers |= 0x0008; break;
                default:
                    if (virtualKey != 0 || !TryVirtualKey(part, out virtualKey))
                    {
                        error = "Use Ctrl, Alt, Shift, or Win plus one letter, number, or function key.";
                        return false;
                    }
                    break;
            }
        }

        if (virtualKey == 0 || modifiers == 0)
        {
            error = "A shortcut requires at least one modifier and one non-modifier key.";
            return false;
        }

        return true;
    }

    private static bool TryVirtualKey(string value, out uint key)
    {
        key = 0;
        if (value.Length == 1 && char.IsAsciiLetterOrDigit(value[0]))
        {
            key = char.ToUpperInvariant(value[0]);
            return true;
        }

        if (value.StartsWith('F') && int.TryParse(value.AsSpan(1), out var function)
            && function is >= 1 and <= 24)
        {
            key = (uint)(0x70 + function - 1);
            return true;
        }

        return false;
    }

    private delegate nint SubclassProcedure(
        nint window,
        uint message,
        nuint wParam,
        nint lParam,
        nuint subclassId,
        nuint referenceData);

    [LibraryImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool RegisterHotKey(nint window, int id, uint modifiers, uint virtualKey);

    [LibraryImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool UnregisterHotKey(nint window, int id);

    [LibraryImport("comctl32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool SetWindowSubclass(
        nint window,
        SubclassProcedure procedure,
        nuint subclassId,
        nuint referenceData);

    [LibraryImport("comctl32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool RemoveWindowSubclass(
        nint window,
        SubclassProcedure procedure,
        nuint subclassId);

    [LibraryImport("comctl32.dll")]
    private static partial nint DefSubclassProc(nint window, uint message, nuint wParam, nint lParam);
}
