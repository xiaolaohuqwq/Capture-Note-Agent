# Architecture

CaptureNoteAgent uses a small versioned JSONL boundary. The portable C# app owns WinUI, `ms-screenclip:`, clipboard bitmap ownership, global hotkeys, Windows Credential Manager, and worker supervision. The Python worker owns path allocation, settings, provider HTTP calls, note rendering/appending, and metadata-only recovery manifests.

The release is an unpackaged, self-contained x64 directory distributed as a ZIP. It requires neither installation nor certificate trust. Windows Credential Manager protects credentials under the current Windows user account without relying on package identity.

Each JSONL request has `version`, `request_id`, `method`, and `payload`. Events echo `request_id`. Standard output is protocol-only; diagnostics use standard error and are redacted. Message size is capped at 1 MiB. Secrets are accepted only in an active request and are never persisted.

The worker keeps Markdown clean and append-only. Before appending, it durably records the target offset, byte length, and SHA-256 hash under local app data. A retry verifies those bytes before appending, preserving crash recovery without adding metadata comments to the note.
