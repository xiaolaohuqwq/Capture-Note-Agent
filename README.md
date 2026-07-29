# CaptureNote

CaptureNote is a packaged Windows desktop app that turns a selected screen region into a durable daily Markdown entry. Windows owns screen capture and secret storage; a bundled Python worker owns OCR/LLM HTTP calls, templates, note storage, and retry manifests.

## Requirements

- Windows 10 x64, build 17763 or later (tested development baseline: Windows 10 Pro N 22H2, build 19045)
- .NET SDK 10.0.302
- `uv` 0.11 or later for development only
- Developer Mode for local packaged-app deployment

Windows 10 Home/Pro 22H2 has passed normal support unless the machine is ESU-enrolled. The minimum version above is a technical compatibility target, not a Microsoft support claim.

## Development

```powershell
dotnet restore CaptureNote.slnx
dotnet build CaptureNote.slnx
dotnet test CaptureNote.slnx
uv sync --project worker --frozen
uv run --project worker pytest
uv run --project worker capturenote-worker
```

API keys are stored in Windows Credential Locker and are sent to the worker only over redirected stdin for the active request. Do not place secrets in tracked files. See `docs/privacy.md` and `docs/architecture.md`.
