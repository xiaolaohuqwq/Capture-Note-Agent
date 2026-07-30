# CaptureNoteAgent

CaptureNoteAgent is a portable Windows desktop app that turns a selected screen region into a durable daily Markdown entry. Windows owns screen capture and secret storage; a bundled Python worker owns OCR/LLM HTTP calls, templates, note storage, and retry manifests.

## Requirements

- Windows 10 x64, build 17763 or later (tested development baseline: Windows 10 Pro N 22H2, build 19045)
- No separate .NET, Python, `uv`, certificate, or installer is required for the portable release
- .NET SDK 10.0.302 and `uv` 0.11 or later are required only for development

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

API keys are stored in Windows Credential Manager and are sent to the worker only over redirected stdin for the active request. Do not place secrets in tracked files. See `docs/privacy.md` and `docs/architecture.md`.

## License

MIT. See `LICENSE`.
