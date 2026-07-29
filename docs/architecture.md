# Architecture

CaptureNote uses a small versioned JSONL boundary. The portable C# app owns WinUI, `ms-screenclip:`, clipboard bitmap ownership, global hotkeys, tray lifecycle, Windows Credential Manager, and worker supervision. The Python worker owns path allocation, settings, provider HTTP calls, note rendering/appending, and metadata-only recovery manifests.

The primary release is an unpackaged, self-contained x64 directory distributed as a ZIP. This avoids requiring users to trust a development certificate. Windows Credential Manager replaces package-identity-dependent `PasswordVault`; credentials remain protected by the current Windows user account. A self-signed MSIX remains an explicit development-only build option.

Each JSONL request has `version`, `request_id`, `method`, and `payload`. Events echo `request_id`. Standard output is protocol-only; diagnostics use standard error and are redacted. Message size is capped at 1 MiB. Secrets are accepted only in an active request and are never persisted.

The worker uses append-only UTF-8 Markdown with a hidden per-job marker. A retry scans for that exact marker before appending, which makes recovery idempotent after a crash around the append boundary.
