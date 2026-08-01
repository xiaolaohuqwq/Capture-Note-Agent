using CaptureNote.Host.Protocol;

namespace CaptureNote.Host.Imaging;

public static class RegionLocator
{
    private const int BytesPerPixel = 4;
    private const int GridColumns = 8;
    private const int GridRows = 6;
    private const int ColorTolerance = 12;
    private const double MinimumMatchRatio = 0.72;

    public static NormalizedBounds? Locate(
        byte[] contextBgra,
        int contextWidth,
        int contextHeight,
        byte[] regionBgra,
        int regionWidth,
        int regionHeight) =>
        Locate(
            contextBgra.AsSpan(),
            contextWidth,
            contextHeight,
            regionBgra.AsSpan(),
            regionWidth,
            regionHeight);

    public static NormalizedBounds? Locate(
        ReadOnlySpan<byte> contextBgra,
        int contextWidth,
        int contextHeight,
        ReadOnlySpan<byte> regionBgra,
        int regionWidth,
        int regionHeight)
    {
        if (!HasExpectedLength(contextBgra, contextWidth, contextHeight)
            || !HasExpectedLength(regionBgra, regionWidth, regionHeight)
            || regionWidth > contextWidth
            || regionHeight > contextHeight)
        {
            return null;
        }

        var samples = CreateSamples(regionWidth, regionHeight);
        var bestMatches = -1;
        var bestLeft = 0;
        var bestTop = 0;
        var maxLeft = contextWidth - regionWidth;
        var maxTop = contextHeight - regionHeight;

        for (var top = 0; top <= maxTop; top++)
        {
            for (var left = 0; left <= maxLeft; left++)
            {
                var matches = 0;
                foreach (var sample in samples)
                {
                    var contextOffset = ((top + sample.Y) * contextWidth + left + sample.X)
                        * BytesPerPixel;
                    var regionOffset = (sample.Y * regionWidth + sample.X) * BytesPerPixel;
                    if (PixelsMatch(contextBgra, contextOffset, regionBgra, regionOffset))
                    {
                        matches++;
                    }
                }

                if (matches > bestMatches)
                {
                    bestMatches = matches;
                    bestLeft = left;
                    bestTop = top;
                    if (matches == samples.Count)
                    {
                        return Normalize(
                            bestLeft,
                            bestTop,
                            regionWidth,
                            regionHeight,
                            contextWidth,
                            contextHeight);
                    }
                }
            }
        }

        return bestMatches >= Math.Ceiling(samples.Count * MinimumMatchRatio)
            ? Normalize(
                bestLeft,
                bestTop,
                regionWidth,
                regionHeight,
                contextWidth,
                contextHeight)
            : null;
    }

    private static bool HasExpectedLength(ReadOnlySpan<byte> pixels, int width, int height) =>
        width > 0
        && height > 0
        && pixels.Length == checked(width * height * BytesPerPixel);

    private static List<PixelPoint> CreateSamples(int width, int height)
    {
        var result = new List<PixelPoint>(GridColumns * GridRows);
        for (var row = 0; row < GridRows; row++)
        {
            var y = Math.Clamp((row * 2 + 1) * height / (GridRows * 2), 0, height - 1);
            for (var column = 0; column < GridColumns; column++)
            {
                var x = Math.Clamp(
                    (column * 2 + 1) * width / (GridColumns * 2),
                    0,
                    width - 1);
                result.Add(new PixelPoint(x, y));
            }
        }
        return result;
    }

    private static bool PixelsMatch(
        ReadOnlySpan<byte> first,
        int firstOffset,
        ReadOnlySpan<byte> second,
        int secondOffset)
    {
        var difference = Math.Abs(first[firstOffset] - second[secondOffset])
            + Math.Abs(first[firstOffset + 1] - second[secondOffset + 1])
            + Math.Abs(first[firstOffset + 2] - second[secondOffset + 2]);
        return difference <= ColorTolerance;
    }

    private static NormalizedBounds Normalize(
        int left,
        int top,
        int width,
        int height,
        int contextWidth,
        int contextHeight) =>
        new(
            (double)left / contextWidth,
            (double)top / contextHeight,
            (double)width / contextWidth,
            (double)height / contextHeight);

    private readonly record struct PixelPoint(int X, int Y);
}
