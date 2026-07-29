# Installation and configuration

The x64 MSIX development package is produced by `scripts/package.ps1`. It creates a temporary self-signed code-signing identity, signs the MSIX, exports `CaptureNote.Development.cer` beside the package, and removes the temporary private key from the personal certificate store. Trust that `.cer` explicitly under the current user's **Trusted People** store before installing the MSIX. This certificate is suitable only for development testing; public distribution requires an appropriate trusted signing identity.

On first launch, choose the notes root, store the PaddleOCR AI Studio token and LLM key, and select a global shortcut. New settings default both OCR models to the AI Studio hosted jobs endpoint. Self-hosted Base URLs and endpoints remain configurable. The app remains in the notification area when its window is closed; use tray Exit to stop it.

Application settings, logs, and pending metadata live under `%LocalAppData%\CaptureNote`. Notes, screenshots, and OCR text live under the selected notes root. Back up that notes root with the same care as other private notes. Uninstalling the app does not remove it.
