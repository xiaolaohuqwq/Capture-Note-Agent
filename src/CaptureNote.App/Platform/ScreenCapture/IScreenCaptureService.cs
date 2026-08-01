using CaptureNote.Host.Protocol;

namespace CaptureNote_App.Platform.ScreenCapture;

public sealed record CapturedImage(byte[] PngBytes, string Sha256);
public sealed record CaptureImages(
    CapturedImage Context,
    CapturedImage Region,
    NormalizedBounds? SelectionBounds,
    ForegroundWindowContext? ForegroundWindow);

public interface IScreenCaptureService
{
    Task<CapturedImage?> CaptureRegionAsync(CancellationToken cancellationToken);
    Task<CaptureImages?> CaptureAsync(
        TimeSpan contextDelay,
        CancellationToken cancellationToken);
}
