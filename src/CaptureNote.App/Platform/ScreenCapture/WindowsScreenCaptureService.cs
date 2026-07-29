using System.Security.Cryptography;
using Windows.ApplicationModel.DataTransfer;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;
using Windows.System;

namespace CaptureNote_App.Platform.ScreenCapture;

public sealed class WindowsScreenCaptureService : IScreenCaptureService
{
    private readonly TimeSpan _timeout;

    public WindowsScreenCaptureService(TimeSpan? timeout = null)
    {
        _timeout = timeout ?? TimeSpan.FromSeconds(45);
    }

    public async Task<CapturedImage?> CaptureRegionAsync(CancellationToken cancellationToken)
    {
        var completion = new TaskCompletionSource<CapturedImage?>(
            TaskCreationOptions.RunContinuationsAsynchronously);
        var handling = 0;

        async void ContentChanged(object? sender, object args)
        {
            if (Interlocked.Exchange(ref handling, 1) != 0)
            {
                return;
            }

            try
            {
                var content = Clipboard.GetContent();
                if (!content.Contains(StandardDataFormats.Bitmap))
                {
                    return;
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
                completion.TrySetResult(
                    new CapturedImage(bytes, Convert.ToHexString(SHA256.HashData(bytes))));
            }
            catch (Exception exception)
            {
                completion.TrySetException(exception);
            }
            finally
            {
                Interlocked.Exchange(ref handling, 0);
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
            using var registration = timeout.Token.Register(
                () => completion.TrySetResult(null));
            return await completion.Task;
        }
        finally
        {
            Clipboard.ContentChanged -= ContentChanged;
        }
    }
}
