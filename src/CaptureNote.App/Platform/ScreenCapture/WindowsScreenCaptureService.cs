using System.ComponentModel;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Runtime.InteropServices;
using System.Text;
using CaptureNote.Host.Imaging;
using CaptureNote.Host.Protocol;
using Windows.ApplicationModel.DataTransfer;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;
using Windows.System;

namespace CaptureNote_App.Platform.ScreenCapture;

public sealed partial class WindowsScreenCaptureService : IScreenCaptureService
{
    private const int SmXVirtualScreen = 76;
    private const int SmYVirtualScreen = 77;
    private const int SmCxVirtualScreen = 78;
    private const int SmCyVirtualScreen = 79;
    private const uint SrcCopy = 0x00CC0020;
    private const uint CaptureBlt = 0x40000000;
    private const uint DibRgbColors = 0;
    private static readonly TimeSpan ClipboardPollInterval = TimeSpan.FromMilliseconds(100);
    private readonly TimeSpan _timeout;

    public WindowsScreenCaptureService(TimeSpan? timeout = null)
    {
        _timeout = timeout ?? TimeSpan.FromSeconds(45);
    }

    public async Task<CapturedImage?> CaptureRegionAsync(CancellationToken cancellationToken) =>
        (await CaptureRegionPixelsAsync(cancellationToken))?.Image;

    private async Task<CapturedPixelImage?> CaptureRegionPixelsAsync(
        CancellationToken cancellationToken)
    {
        var initialSequence = GetClipboardSequenceNumber();
        using var clipboardChanged = new SemaphoreSlim(0, 1);

        void ContentChanged(object? sender, object args)
        {
            if (clipboardChanged.CurrentCount == 0)
            {
                try
                {
                    clipboardChanged.Release();
                }
                catch (SemaphoreFullException)
                {
                    // Another clipboard notification is already queued.
                }
            }
        }

        Clipboard.ContentChanged += ContentChanged;
        try
        {
            if (!await Launcher.LaunchUriAsync(new Uri("ms-screenclip:")))
            {
                throw new InvalidOperationException("Windows could not open the screen clipping overlay.");
            }

            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(_timeout);
            try
            {
                while (true)
                {
                    timeout.Token.ThrowIfCancellationRequested();
                    if (GetClipboardSequenceNumber() != initialSequence)
                    {
                        var image = await TryReadClipboardImageAsync();
                        if (image is not null)
                        {
                            return image;
                        }
                    }

                    _ = await clipboardChanged.WaitAsync(ClipboardPollInterval, timeout.Token);
                }
            }
            catch (OperationCanceledException)
            {
                return null;
            }
        }
        finally
        {
            Clipboard.ContentChanged -= ContentChanged;
        }
    }

    public async Task<CaptureImages?> CaptureAsync(
        TimeSpan contextDelay,
        CancellationToken cancellationToken)
    {
        if (contextDelay < TimeSpan.Zero || contextDelay > TimeSpan.FromSeconds(5))
        {
            throw new ArgumentOutOfRangeException(nameof(contextDelay));
        }

        await Task.Delay(contextDelay, cancellationToken);
        var context = await CaptureVirtualDesktopAsync(cancellationToken);
        var foregroundWindow = CaptureForegroundWindow(
            context.ScreenLeft,
            context.ScreenTop,
            context.Width,
            context.Height);
        var region = await CaptureRegionPixelsAsync(cancellationToken);
        if (region is null)
        {
            return null;
        }

        var selectionBounds = RegionLocator.Locate(
            context.Pixels,
            context.Width,
            context.Height,
            region.Pixels,
            region.Width,
            region.Height);
        return new CaptureImages(
            context.Image,
            region.Image,
            selectionBounds,
            foregroundWindow);
    }

    private static async Task<CapturedPixelImage> CaptureVirtualDesktopAsync(
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var left = GetSystemMetrics(SmXVirtualScreen);
        var top = GetSystemMetrics(SmYVirtualScreen);
        var width = GetSystemMetrics(SmCxVirtualScreen);
        var height = GetSystemMetrics(SmCyVirtualScreen);
        if (width <= 0 || height <= 0)
        {
            throw new InvalidOperationException("Windows returned an invalid virtual desktop size.");
        }

        var screenDc = GetDC(0);
        if (screenDc == 0)
        {
            throw new Win32Exception(Marshal.GetLastWin32Error());
        }

        nint memoryDc = 0;
        nint bitmap = 0;
        nint previous = 0;
        try
        {
            memoryDc = CreateCompatibleDC(screenDc);
            bitmap = CreateCompatibleBitmap(screenDc, width, height);
            if (memoryDc == 0 || bitmap == 0)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error());
            }

            previous = SelectObject(memoryDc, bitmap);
            if (previous == 0 || !BitBlt(
                    memoryDc, 0, 0, width, height, screenDc, left, top, SrcCopy | CaptureBlt))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error());
            }

            var pixels = new byte[checked(width * height * 4)];
            var bitmapInfo = new BitmapInfo
            {
                Header = new BitmapInfoHeader
                {
                    Size = (uint)Marshal.SizeOf<BitmapInfoHeader>(),
                    Width = width,
                    Height = -height,
                    Planes = 1,
                    BitCount = 32,
                },
            };
            if (GetDIBits(
                    memoryDc, bitmap, 0, (uint)height, pixels, ref bitmapInfo, DibRgbColors) == 0)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error());
            }

            using var output = new InMemoryRandomAccessStream();
            var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, output);
            encoder.SetPixelData(
                BitmapPixelFormat.Bgra8,
                BitmapAlphaMode.Ignore,
                (uint)width,
                (uint)height,
                96,
                96,
                pixels);
            await encoder.FlushAsync();
            cancellationToken.ThrowIfCancellationRequested();
            var bytes = new byte[output.Size];
            output.Seek(0);
            using var reader = new DataReader(output.GetInputStreamAt(0));
            await reader.LoadAsync((uint)output.Size);
            reader.ReadBytes(bytes);
            return new CapturedPixelImage(
                new CapturedImage(bytes, Convert.ToHexString(SHA256.HashData(bytes))),
                pixels,
                width,
                height,
                left,
                top);
        }
        finally
        {
            if (previous != 0 && memoryDc != 0)
            {
                _ = SelectObject(memoryDc, previous);
            }
            if (bitmap != 0)
            {
                _ = DeleteObject(bitmap);
            }
            if (memoryDc != 0)
            {
                _ = DeleteDC(memoryDc);
            }
            _ = ReleaseDC(0, screenDc);
        }
    }

    private static async Task<CapturedPixelImage?> TryReadClipboardImageAsync()
    {
        try
        {
            var content = Clipboard.GetContent();
            if (!content.Contains(StandardDataFormats.Bitmap))
            {
                return null;
            }

            var reference = await content.GetBitmapAsync();
            using var source = await reference.OpenReadAsync();
            var decoder = await BitmapDecoder.CreateAsync(source);
            using var output = new InMemoryRandomAccessStream();
            var pixels = await decoder.GetPixelDataAsync(
                BitmapPixelFormat.Bgra8,
                BitmapAlphaMode.Premultiplied,
                new BitmapTransform(),
                ExifOrientationMode.RespectExifOrientation,
                ColorManagementMode.ColorManageToSRgb);
            var pixelBytes = pixels.DetachPixelData();
            var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, output);
            encoder.SetPixelData(
                BitmapPixelFormat.Bgra8,
                BitmapAlphaMode.Premultiplied,
                decoder.OrientedPixelWidth,
                decoder.OrientedPixelHeight,
                decoder.DpiX,
                decoder.DpiY,
                pixelBytes);
            await encoder.FlushAsync();
            var bytes = new byte[output.Size];
            output.Seek(0);
            using var reader = new DataReader(output.GetInputStreamAt(0));
            await reader.LoadAsync((uint)output.Size);
            reader.ReadBytes(bytes);
            return new CapturedPixelImage(
                new CapturedImage(bytes, Convert.ToHexString(SHA256.HashData(bytes))),
                pixelBytes,
                checked((int)decoder.OrientedPixelWidth),
                checked((int)decoder.OrientedPixelHeight));
        }
        catch (Exception exception) when (IsTransientClipboardFailure(exception))
        {
            return null;
        }
    }

    private static bool IsTransientClipboardFailure(Exception exception) =>
        exception is COMException
            or IOException
            or UnauthorizedAccessException
            or InvalidOperationException
            or ArgumentException;

    private static ForegroundWindowContext? CaptureForegroundWindow(
        int screenLeft,
        int screenTop,
        int screenWidth,
        int screenHeight)
    {
        var window = GetForegroundWindow();
        if (window == 0 || !GetWindowRect(window, out var rectangle))
        {
            return null;
        }

        _ = GetWindowThreadProcessId(window, out var processId);
        string processName;
        try
        {
            processName = Process.GetProcessById(checked((int)processId)).ProcessName;
        }
        catch (Exception exception) when (exception is ArgumentException
            or InvalidOperationException
            or Win32Exception)
        {
            processName = string.Empty;
        }

        var titleLength = Math.Clamp(GetWindowTextLength(window), 0, 4096);
        var titleBuilder = new StringBuilder(titleLength + 1);
        _ = GetWindowText(window, titleBuilder, titleBuilder.Capacity);
        var bounds = NormalizeWindowBounds(
            rectangle,
            screenLeft,
            screenTop,
            screenWidth,
            screenHeight);
        return bounds is null
            ? null
            : new ForegroundWindowContext(processName, titleBuilder.ToString(), bounds);
    }

    private static NormalizedBounds? NormalizeWindowBounds(
        NativeRectangle rectangle,
        int screenLeft,
        int screenTop,
        int screenWidth,
        int screenHeight)
    {
        var left = Math.Clamp(rectangle.Left - screenLeft, 0, screenWidth);
        var top = Math.Clamp(rectangle.Top - screenTop, 0, screenHeight);
        var right = Math.Clamp(rectangle.Right - screenLeft, 0, screenWidth);
        var bottom = Math.Clamp(rectangle.Bottom - screenTop, 0, screenHeight);
        if (right <= left || bottom <= top)
        {
            return null;
        }

        return new NormalizedBounds(
            (double)left / screenWidth,
            (double)top / screenHeight,
            (double)(right - left) / screenWidth,
            (double)(bottom - top) / screenHeight);
    }

    private sealed record CapturedPixelImage(
        CapturedImage Image,
        byte[] Pixels,
        int Width,
        int Height,
        int ScreenLeft = 0,
        int ScreenTop = 0);

    [LibraryImport("user32.dll")]
    private static partial uint GetClipboardSequenceNumber();

    [LibraryImport("user32.dll")]
    private static partial nint GetForegroundWindow();

    [LibraryImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool GetWindowRect(nint window, out NativeRectangle rectangle);

    [LibraryImport("user32.dll", SetLastError = true)]
    private static partial uint GetWindowThreadProcessId(nint window, out uint processId);

    [LibraryImport("user32.dll", EntryPoint = "GetWindowTextLengthW", StringMarshalling = StringMarshalling.Utf16)]
    private static partial int GetWindowTextLength(nint window);

    [DllImport("user32.dll", EntryPoint = "GetWindowTextW", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(nint window, StringBuilder value, int maximumCount);

    [LibraryImport("user32.dll", SetLastError = true)]
    private static partial int GetSystemMetrics(int index);

    [LibraryImport("user32.dll", SetLastError = true)]
    private static partial nint GetDC(nint window);

    [LibraryImport("user32.dll")]
    private static partial int ReleaseDC(nint window, nint deviceContext);

    [LibraryImport("gdi32.dll", SetLastError = true)]
    private static partial nint CreateCompatibleDC(nint deviceContext);

    [LibraryImport("gdi32.dll", SetLastError = true)]
    private static partial nint CreateCompatibleBitmap(nint deviceContext, int width, int height);

    [LibraryImport("gdi32.dll", SetLastError = true)]
    private static partial nint SelectObject(nint deviceContext, nint value);

    [LibraryImport("gdi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool BitBlt(
        nint destination,
        int x,
        int y,
        int width,
        int height,
        nint source,
        int sourceX,
        int sourceY,
        uint operation);

    [LibraryImport("gdi32.dll", SetLastError = true)]
    private static partial int GetDIBits(
        nint deviceContext,
        nint bitmap,
        uint startScan,
        uint scanLines,
        [Out] byte[] pixels,
        ref BitmapInfo bitmapInfo,
        uint usage);

    [LibraryImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool DeleteObject(nint value);

    [LibraryImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool DeleteDC(nint deviceContext);

    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapInfoHeader
    {
        public uint Size;
        public int Width;
        public int Height;
        public ushort Planes;
        public ushort BitCount;
        public uint Compression;
        public uint SizeImage;
        public int XPelsPerMeter;
        public int YPelsPerMeter;
        public uint ColorsUsed;
        public uint ColorsImportant;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapInfo
    {
        public BitmapInfoHeader Header;
        public uint Colors;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativeRectangle
    {
        public int Left;
        public int Top;
        public int Right;
        public int Bottom;
    }
}
