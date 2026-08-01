# CaptureNoteAgent 1.0.0

Initial Windows 10 x64 development release: screen-region capture, configurable PaddleOCR endpoints, OpenAI-compatible summary providers, strict Markdown templates, global hotkey, protected credentials, and idempotent pending-job recovery.

The capture pipeline now records both the selected region and full virtual desktop, runs separate PP-OCRv6 and PaddleOCR-VL-1.6 requests, and uses the selection position plus foreground-window metadata to distinguish Web, Chat, and Other scenes. Note templates expose the selected screenshot, full-screen screenshot, OCR text, summary, capture time, and a scene-dependent source value. Concrete schedule messages can create an idempotent Microsoft To Do task through delegated Microsoft Graph authorization or invoke a configured command without a shell.

The primary release artifact is a self-contained portable ZIP. Its top level contains `CaptureNoteAgent.exe` and an `app` runtime directory, keeping framework files out of the user-facing directory. Extract it and run `CaptureNoteAgent.exe`; no certificate installation, Python runtime, or `uv` is required. Secrets use Windows Credential Manager so they remain protected without package identity.

The desktop UI uses a conventional command layout and a separate settings view rather than tabs. The supported interface languages are Simplified Chinese and English, with the saved choice applied to the main window, settings, and status messages.

Technical minimum: Windows 10 build 17763. Ordinary Windows 10 Home/Pro 22H2 is beyond normal Microsoft support unless covered by ESU; this release does not claim otherwise.
