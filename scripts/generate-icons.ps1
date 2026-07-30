[CmdletBinding()]
param(
    [string]$Source
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

if ([string]::IsNullOrWhiteSpace($Source)) {
    $Source = Join-Path $PSScriptRoot "..\src\CaptureNote.App\Assets\AppLogo.png"
}

$sourcePath = [System.IO.Path]::GetFullPath($Source)
$assetsDirectory = Split-Path -Parent $sourcePath
if (-not (Test-Path -LiteralPath $sourcePath -PathType Leaf)) {
    throw "Logo source was not found at $sourcePath"
}

function New-LogoBitmap([System.Drawing.Image]$Image, [int]$Width, [int]$Height, [int]$MarkSize) {
    $bitmap = [System.Drawing.Bitmap]::new(
        $Width,
        $Height,
        [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.Clear([System.Drawing.Color]::Transparent)
        $graphics.CompositingMode = [System.Drawing.Drawing2D.CompositingMode]::SourceCopy
        $graphics.CompositingQuality = [System.Drawing.Drawing2D.CompositingQuality]::HighQuality
        $graphics.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $graphics.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
        $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality

        $scale = [Math]::Min($MarkSize / $Image.Width, $MarkSize / $Image.Height)
        $drawWidth = [Math]::Max(1, [int][Math]::Round($Image.Width * $scale))
        $drawHeight = [Math]::Max(1, [int][Math]::Round($Image.Height * $scale))
        $x = [int](($Width - $drawWidth) / 2)
        $y = [int](($Height - $drawHeight) / 2)
        $graphics.DrawImage($Image, $x, $y, $drawWidth, $drawHeight)
    }
    finally {
        $graphics.Dispose()
    }

    return $bitmap
}

function Save-LogoPng(
    [System.Drawing.Image]$Image,
    [string]$Name,
    [int]$Width,
    [int]$Height,
    [int]$MarkSize) {
    $bitmap = New-LogoBitmap $Image $Width $Height $MarkSize
    try {
        $bitmap.Save(
            (Join-Path $assetsDirectory $Name),
            [System.Drawing.Imaging.ImageFormat]::Png)
    }
    finally {
        $bitmap.Dispose()
    }
}

function Convert-BitmapToPngBytes([System.Drawing.Bitmap]$Bitmap) {
    $stream = [System.IO.MemoryStream]::new()
    try {
        $Bitmap.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
        return ,$stream.ToArray()
    }
    finally {
        $stream.Dispose()
    }
}

function Save-MultiSizeIcon([System.Drawing.Image]$Image, [string]$Path) {
    $frames = @()
    foreach ($size in @(16, 20, 24, 32, 40, 48, 64, 128, 256)) {
        $markSize = [Math]::Max(1, [int][Math]::Round($size * 0.88))
        $bitmap = New-LogoBitmap $Image $size $size $markSize
        try {
            $frames += [pscustomobject]@{
                Size = $size
                Bytes = [byte[]](Convert-BitmapToPngBytes $bitmap)
            }
        }
        finally {
            $bitmap.Dispose()
        }
    }

    $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::Create)
    $writer = [System.IO.BinaryWriter]::new($stream)
    try {
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]$frames.Count)

        $offset = 6 + (16 * $frames.Count)
        foreach ($frame in $frames) {
            $encodedSize = if ($frame.Size -ge 256) { 0 } else { $frame.Size }
            $writer.Write([byte]$encodedSize)
            $writer.Write([byte]$encodedSize)
            $writer.Write([byte]0)
            $writer.Write([byte]0)
            $writer.Write([uint16]1)
            $writer.Write([uint16]32)
            $writer.Write([uint32]$frame.Bytes.Length)
            $writer.Write([uint32]$offset)
            $offset += $frame.Bytes.Length
        }

        foreach ($frame in $frames) {
            $writer.Write($frame.Bytes)
        }
    }
    finally {
        $writer.Dispose()
        $stream.Dispose()
    }
}

$sourceImage = [System.Drawing.Image]::FromFile($sourcePath)
try {
    Save-LogoPng $sourceImage "Square150x150Logo.scale-200.png" 300 300 270
    Save-LogoPng $sourceImage "Square44x44Logo.scale-200.png" 88 88 76
    Save-LogoPng $sourceImage "Square44x44Logo.targetsize-24_altform-unplated.png" 24 24 21
    Save-LogoPng $sourceImage "Square44x44Logo.targetsize-48_altform-lightunplated.png" 48 48 42
    Save-LogoPng $sourceImage "StoreLogo.png" 50 50 44
    Save-LogoPng $sourceImage "LockScreenLogo.scale-200.png" 48 48 42
    Save-LogoPng $sourceImage "Wide310x150Logo.scale-200.png" 620 300 240
    Save-LogoPng $sourceImage "SplashScreen.scale-200.png" 1240 600 300
    Save-MultiSizeIcon $sourceImage (Join-Path $assetsDirectory "AppIcon.ico")
}
finally {
    $sourceImage.Dispose()
}
