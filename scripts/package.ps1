[CmdletBinding()]
param(
    [ValidateSet("Debug", "Release")]
    [string]$Configuration = "Release"
)

$ErrorActionPreference = "Stop"
$repositoryRoot = Split-Path -Parent $PSScriptRoot
$artifactsDirectory = Join-Path $repositoryRoot "artifacts"
$workerOutput = Join-Path $repositoryRoot "artifacts\worker"
$workerDirectory = Join-Path $workerOutput "capturenote-worker"
$workerExecutable = Join-Path $workerDirectory "capturenote-worker.exe"
$portableDirectory = Join-Path $repositoryRoot "artifacts\CaptureNoteAgent-portable-win-x64"
$portableAppDirectory = Join-Path $portableDirectory "app"
$portableLauncher = Join-Path $portableDirectory "CaptureNoteAgent.exe"
$portableExecutable = Join-Path $portableAppDirectory "CaptureNoteAgent.App.exe"
$portableWorkerExecutable = Join-Path $portableAppDirectory "worker\capturenote-worker.exe"
$portableResourceIndex = Join-Path $portableAppDirectory "resources.pri"
$portableArchive = Join-Path $repositoryRoot "artifacts\CaptureNoteAgent-portable-win-x64.zip"

function Assert-LastExitCode([string]$Step) {
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed with exit code $LASTEXITCODE"
    }
}

Push-Location $repositoryRoot
try {
    uv sync --project worker --frozen
    Assert-LastExitCode "uv sync"
    uv run --project worker pytest
    Assert-LastExitCode "pytest"
    uv run --project worker ruff check .
    Assert-LastExitCode "ruff check"
    uv run --project worker ruff format --check .
    Assert-LastExitCode "ruff format"
    uv run --project worker pyright --project worker
    Assert-LastExitCode "pyright"

    uv run --project worker pyinstaller `
        --noconfirm `
        --clean `
        --onedir `
        --name capturenote-worker `
        --paths worker/src `
        --distpath $workerOutput `
        --workpath (Join-Path $repositoryRoot "artifacts\pyinstaller-build") `
        --specpath (Join-Path $repositoryRoot "artifacts") `
        worker/launcher.py
    Assert-LastExitCode "PyInstaller"

    if (-not (Test-Path -LiteralPath $workerExecutable -PathType Leaf)) {
        throw "Bundled worker executable was not created at $workerExecutable"
    }

    Get-ChildItem -LiteralPath $workerDirectory -Recurse -Filter "*.cp312-win_amd64.pyd" |
        ForEach-Object {
            $portableName = $_.Name -replace "\.cp312-win_amd64\.pyd$", ".pyd"
            Move-Item -LiteralPath $_.FullName -Destination (Join-Path $_.DirectoryName $portableName)
        }

    $pingRequest = '{"version":1,"request_id":"package-ping","method":"ping","payload":{}}'
    $pingResponse = $pingRequest | & $workerExecutable
    Assert-LastExitCode "bundled worker ping"
    if (($pingResponse -join "`n") -notmatch '"message":"pong"') {
        throw "Bundled worker did not return a valid ping response."
    }

    dotnet restore CaptureNote.slnx
    Assert-LastExitCode "dotnet restore"
    dotnet build CaptureNote.slnx -c $Configuration
    Assert-LastExitCode "dotnet build"
    dotnet test CaptureNote.slnx -c $Configuration --no-build
    Assert-LastExitCode "dotnet test"

    $resolvedArtifacts = [System.IO.Path]::GetFullPath($artifactsDirectory).TrimEnd('\') + '\'
    $resolvedPortable = [System.IO.Path]::GetFullPath($portableDirectory)
    if (-not $resolvedPortable.StartsWith($resolvedArtifacts, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Portable output must remain inside the repository artifacts directory."
    }
    if (Test-Path -LiteralPath $portableDirectory) {
        Remove-Item -LiteralPath $portableDirectory -Recurse -Force
    }
    if (Test-Path -LiteralPath $portableArchive) {
        Remove-Item -LiteralPath $portableArchive -Force
    }

    dotnet publish src/CaptureNote.App/CaptureNote.App.csproj `
        -c $Configuration `
        -p:Platform=x64 `
        -p:RuntimeIdentifier=win-x64 `
        -p:WindowsPackageType=None `
        -p:WindowsAppSDKSelfContained=true `
        -p:SelfContained=true `
        -p:DebugSymbols=false `
        -p:DebugType=None `
        --output $portableAppDirectory
    Assert-LastExitCode "portable dotnet publish"

    if (-not (Test-Path -LiteralPath $portableExecutable -PathType Leaf)) {
        throw "Portable app executable was not created at $portableExecutable"
    }
    if (-not (Test-Path -LiteralPath $portableWorkerExecutable -PathType Leaf)) {
        throw "Portable app output does not contain the bundled worker executable."
    }
    if (-not (Test-Path -LiteralPath $portableResourceIndex -PathType Leaf)) {
        throw "Portable app output does not contain the unpackaged WinUI resource index."
    }
    foreach ($xamlResource in @("App.xbf", "MainPage.xbf", "MainWindow.xbf")) {
        if (-not (Test-Path -LiteralPath (Join-Path $portableAppDirectory $xamlResource) -PathType Leaf)) {
            throw "Portable app output does not contain $xamlResource."
        }
    }

    $retainedCultures = @("en-us", "zh-cn")
    Get-ChildItem -LiteralPath $portableAppDirectory -Directory |
        Where-Object {
            $_.Name -match '^[a-z]{2,3}(?:-[A-Za-z0-9]+)+$' -and
            $_.Name.ToLowerInvariant() -notin $retainedCultures
        } |
        ForEach-Object {
            $resolvedCultureDirectory = [System.IO.Path]::GetFullPath($_.FullName)
            if (-not $resolvedCultureDirectory.StartsWith(
                $resolvedPortable + '\',
                [System.StringComparison]::OrdinalIgnoreCase)) {
                throw "Culture resource directory must remain inside the portable output."
            }

            Remove-Item -LiteralPath $resolvedCultureDirectory -Recurse -Force
        }

    $launcherSource = Join-Path $repositoryRoot "src\CaptureNote.Launcher\Program.cs"
    $launcherIcon = Join-Path $repositoryRoot "src\CaptureNote.App\Assets\AppIcon.ico"
    $compilerCandidates = @(
        (Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        (Join-Path $env:WINDIR "Microsoft.NET\Framework\v4.0.30319\csc.exe")
    )
    $csharpCompiler = $compilerCandidates |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if (-not $csharpCompiler) {
        throw "The Windows .NET Framework C# compiler was not found."
    }

    & $csharpCompiler `
        /nologo `
        /target:winexe `
        /optimize+ `
        /platform:anycpu `
        "/win32icon:$launcherIcon" `
        "/out:$portableLauncher" `
        $launcherSource
    Assert-LastExitCode "portable launcher build"
    if (-not (Test-Path -LiteralPath $portableLauncher -PathType Leaf)) {
        throw "Portable launcher was not created at $portableLauncher"
    }

    Compress-Archive `
        -Path (Join-Path $portableDirectory "*") `
        -DestinationPath $portableArchive `
        -CompressionLevel Optimal `
        -Force
}
finally {
    Pop-Location
}
