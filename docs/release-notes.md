# CaptureNote 0.1.0

Initial Windows 10 x64 development release: screen-region capture, configurable PaddleOCR endpoints, OpenAI-compatible summary providers, strict Markdown templates, global hotkey, tray lifecycle, protected credentials, and idempotent pending-job recovery.

The primary release artifact is a self-contained portable ZIP. Extract it and run `CaptureNote.App.exe`; no certificate installation, Python runtime, `uv`, or MSIX deployment is required. Secrets use Windows Credential Manager so they remain protected without package identity.

Technical minimum: Windows 10 build 17763. Ordinary Windows 10 Home/Pro 22H2 is beyond normal Microsoft support unless covered by ESU; this release does not claim otherwise.
