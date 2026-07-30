using System.Security.Cryptography;
using System.Runtime.InteropServices;
using Windows.ApplicationModel.DataTransfer;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;
using Windows.System;

namespace CaptureNote_App.Platform.ScreenCapture;

public sealed partial class WindowsScreenCaptureService : IScreenCaptureService
{
    private static readonly TimeSpan ClipboardPollInterval = TimeSpan.FromMilliseconds(100);
    private readonly TimeSpan _timeout;

    public WindowsScreenCaptureService(TimeSpan? timeout = null)
    {
        _timeout = timeout ?? TimeSpan.FromSeconds(45);
    }

    public async Task<CapturedImage?> CaptureRegionAsync(CancellationToken cancellationToken)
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

    private static async Task<CapturedImage?> TryReadClipboardImageAsync()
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
            var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, output);
            encoder.SetPixelData(
                BitmapPixelFormat.Bgra8,
                BitmapAlphaMode.Premultiplied,
                decoder.OrientedPixelWidth,
                decoder.OrientedPixelHeight,
                decoder.DpiX,
                decoder.DpiY,
                pixels.DetachPixelData());
            await encoder.FlushAsync();
            var bytes = new byte[output.Size];
            output.Seek(0);
            using var reader = new DataReader(output.GetInputStreamAt(0));
            await reader.LoadAsync((uint)output.Size);
            reader.ReadBytes(bytes);
            return new CapturedImage(bytes, Convert.ToHexString(SHA256.HashData(bytes)));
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

    [LibraryImport("user32.dll")]
    private static partial uint GetClipboardSequenceNumber();
}
