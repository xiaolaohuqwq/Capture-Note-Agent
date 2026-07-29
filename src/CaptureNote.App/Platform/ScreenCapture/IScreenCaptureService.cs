namespace CaptureNote_App.Platform.ScreenCapture;

public sealed record CapturedImage(byte[] PngBytes, string Sha256);

public interface IScreenCaptureService
{
    Task<CapturedImage?> CaptureRegionAsync(CancellationToken cancellationToken);
}

