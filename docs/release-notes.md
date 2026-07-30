# CaptureNote 0.1.0

Initial Windows 10 x64 development release: screen-region capture, configurable PaddleOCR endpoints, OpenAI-compatible summary providers, strict Markdown templates, global hotkey, protected credentials, and idempotent pending-job recovery.

The primary release artifact is a self-contained portable ZIP. Its top level contains `CaptureNote.exe` and an `app` runtime directory, keeping framework files out of the user-facing directory. Extract it and run `CaptureNote.exe`; no certificate installation, Python runtime, `uv`, or MSIX deployment is required. Secrets use Windows Credential Manager so they remain protected without package identity.

The desktop UI uses a conventional command layout and a separate settings view rather than tabs. The supported interface languages are Simplified Chinese and English, with the saved choice applied to the main window, settings, and status messages.

Technical minimum: Windows 10 build 17763. Ordinary Windows 10 Home/Pro 22H2 is beyond normal Microsoft support unless covered by ESU; this release does not claim otherwise.
