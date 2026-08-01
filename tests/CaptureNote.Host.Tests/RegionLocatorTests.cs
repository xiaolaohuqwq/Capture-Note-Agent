using CaptureNote.Host.Imaging;

namespace CaptureNote.Host.Tests;

public sealed class RegionLocatorTests
{
    [Fact]
    public void FindsExactRegionAndReturnsNormalizedBounds()
    {
        const int contextWidth = 12;
        const int contextHeight = 8;
        var context = CreatePixels(contextWidth, contextHeight);
        var region = Crop(context, contextWidth, left: 4, top: 2, width: 5, height: 3);

        var result = RegionLocator.Locate(
            context,
            contextWidth,
            contextHeight,
            region,
            regionWidth: 5,
            regionHeight: 3);

        Assert.NotNull(result);
        Assert.Equal(4d / 12, result.Left, precision: 8);
        Assert.Equal(2d / 8, result.Top, precision: 8);
        Assert.Equal(5d / 12, result.Width, precision: 8);
        Assert.Equal(3d / 8, result.Height, precision: 8);
    }

    [Fact]
    public void RejectsRegionThatIsNotOnTheCapturedDesktop()
    {
        var context = CreatePixels(12, 8);
        var region = Enumerable.Repeat((byte)255, 5 * 3 * 4).ToArray();

        var result = RegionLocator.Locate(context, 12, 8, region, 5, 3);

        Assert.Null(result);
    }

    private static byte[] CreatePixels(int width, int height)
    {
        var pixels = new byte[width * height * 4];
        for (var y = 0; y < height; y++)
        {
            for (var x = 0; x < width; x++)
            {
                var offset = (y * width + x) * 4;
                pixels[offset] = (byte)(x * 13 + y);
                pixels[offset + 1] = (byte)(y * 17 + x);
                pixels[offset + 2] = (byte)(x * 7 + y * 11);
                pixels[offset + 3] = 255;
            }
        }
        return pixels;
    }

    private static byte[] Crop(
        byte[] source,
        int sourceWidth,
        int left,
        int top,
        int width,
        int height)
    {
        var result = new byte[width * height * 4];
        for (var y = 0; y < height; y++)
        {
            Array.Copy(
                source,
                ((top + y) * sourceWidth + left) * 4,
                result,
                y * width * 4,
                width * 4);
        }
        return result;
    }
}
