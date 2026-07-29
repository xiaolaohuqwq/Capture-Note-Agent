# Installation and configuration

Run `scripts/package.ps1` to produce `artifacts/CaptureNote-portable-win-x64.zip`. Extract the complete archive to a writable folder and run `CaptureNote.App.exe`. The portable release includes the .NET runtime, Windows App SDK, and Python worker; it does not require installation, a certificate, Python, `uv`, or the source tree. Keep the extracted files together rather than running the executable from inside the ZIP.

The portable executable is currently unsigned, so Windows SmartScreen may show an unrecognized-app warning after download. Avoiding that warning for public distribution requires Microsoft Store distribution or a trusted code-signing certificate; it does not require users to install a certificate manually. Developers can still build the optional self-signed MSIX with `scripts/package.ps1 -BuildDevelopmentMsix`.

On first launch, choose the notes root, store the PaddleOCR AI Studio token and LLM key, and select a global shortcut. New settings default both OCR models to the AI Studio hosted jobs endpoint. Self-hosted Base URLs and endpoints remain configurable. The app remains in the notification area when its window is closed; use tray Exit to stop it.

Application settings, logs, and pending metadata live under `%LocalAppData%\CaptureNote`. API keys live in the current user's Windows Credential Manager. Notes, screenshots, and OCR text live under the selected notes root. Back up that notes root with the same care as other private notes. Deleting the portable application folder does not remove the notes directory.
