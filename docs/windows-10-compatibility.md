# Windows 10 compatibility record

Recorded on 2026-07-30.

| Item | Observed value |
| --- | --- |
| Edition | Windows 10 Pro N |
| Version/build | 22H2 / 19045 |
| Architecture | x64 |
| .NET SDK | 10.0.302 |
| WinUI template package | Microsoft.WindowsAppSDK.WinUI.CSharp.Templates 0.0.6-alpha |
| Windows App SDK package | 2.3.1 |
| Target/minimum | 10.0.26100.0 / 10.0.17763.0 |

Automated build and platform spikes are recorded here as they are run. The following require interactive confirmation on this machine: region selection/cancel, clipboard bitmap delivery, tray interaction, hotkey while hidden, multi-monitor DPI behavior, and FolderPicker selection of a Chinese path.

Automated observations on 2026-07-30:

- Debug x64 packaged-identity launch produced a responsive `CaptureNote` window on build 19045.
- The app initialized its long-lived Python worker, Win32 hotkey listener, and notification-area service without an immediate process failure.
- C# integration tests started the development worker and completed UTF-8 ping and Chinese-path capture allocation.
- C# integration tests completed a harmless local OCR/LLM pipeline through the real Python worker, observed ordered progress, wrote PNG/TXT/Markdown artifacts, and cancelled a blocked OCR request back to a retryable `ImageSaved` stage.
- Protocol regression tests reject and drain an oversized JSONL line before accepting the next request, reject invalid cancellation payloads, and treat accidental worker stdout as a protocol violation.
- The PyInstaller onedir worker completed a standalone JSONL ping.
- The generated x64 MSIX contains the complete worker directory and declares minimum version `10.0.17763.0`.
- The self-contained portable x64 app launched from a temporary extraction of the final ZIP, initialized its bundled worker and tray icon, and remained responsive for 75 seconds without package identity or a trusted certificate.

Interactive status remains intentionally unclaimed until a person completes `docs/manual-test-checklist.md`.

This app targets Windows 10 technically. It does not claim that ordinary Windows 10 Home/Pro 22H2 remains in Microsoft support.
