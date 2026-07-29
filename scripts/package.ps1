[CmdletBinding()]
param(
    [ValidateSet("Debug", "Release")]
    [string]$Configuration = "Release"
)

$ErrorActionPreference = "Stop"
$repositoryRoot = Split-Path -Parent $PSScriptRoot
$workerOutput = Join-Path $repositoryRoot "artifacts\worker"
$workerDirectory = Join-Path $workerOutput "capturenote-worker"
$workerExecutable = Join-Path $workerDirectory "capturenote-worker.exe"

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
    uv run --project worker pyright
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
    dotnet publish src/CaptureNote.App/CaptureNote.App.csproj `
        -c $Configuration `
        -p:Platform=x64 `
        -p:GenerateAppxPackageOnBuild=true `
        -p:AppxPackageSigningEnabled=false `
        -p:AppxBundle=Never `
        -p:DebugSymbols=false `
        -p:DebugType=None
    Assert-LastExitCode "dotnet publish"

    $msix = Get-ChildItem `
        -Path (Join-Path $repositoryRoot "src\CaptureNote.App\AppPackages") `
        -Filter *.msix `
        -Recurse | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($null -eq $msix) {
        throw "The packaged MSIX was not created."
    }

    $packageEntries = tar -tf $msix.FullName
    Assert-LastExitCode "MSIX content inspection"
    if ($packageEntries -notcontains "worker/capturenote-worker.exe") {
        throw "The app output does not contain the bundled worker executable."
    }
}
finally {
    Pop-Location
}
