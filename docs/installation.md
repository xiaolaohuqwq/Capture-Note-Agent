# Installation and configuration

The x64 MSIX development package is produced by `scripts/package.ps1`. A local self-signed certificate is suitable only for development testing and must be trusted explicitly on the test machine. Public distribution requires an appropriate trusted signing identity.

On first launch, choose the notes root, configure both provider contracts, store API keys, and select a global shortcut. The app remains in the notification area when its window is closed; use tray Exit to stop it.

Application settings, logs, and pending metadata live under `%LocalAppData%\CaptureNote`. Notes, screenshots, and OCR text live under the selected notes root. Back up that notes root with the same care as other private notes. Uninstalling the app does not remove it.
