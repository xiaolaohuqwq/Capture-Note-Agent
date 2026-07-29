# Architecture

CaptureNote uses a small versioned JSONL boundary. The packaged C# app owns WinUI, `ms-screenclip:`, clipboard bitmap ownership, global hotkeys, tray lifecycle, Credential Locker, and worker supervision. The Python worker owns path allocation, settings, provider HTTP calls, note rendering/appending, and metadata-only recovery manifests.

Each JSONL request has `version`, `request_id`, `method`, and `payload`. Events echo `request_id`. Standard output is protocol-only; diagnostics use standard error and are redacted. Message size is capped at 1 MiB. Secrets are accepted only in an active request and are never persisted.

The worker uses append-only UTF-8 Markdown with a hidden per-job marker. A retry scans for that exact marker before appending, which makes recovery idempotent after a crash around the append boundary.
