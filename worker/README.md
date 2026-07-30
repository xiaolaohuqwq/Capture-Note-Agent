# CaptureNoteAgent worker

The worker is a long-lived, protocol-only JSONL process. Run it with:

```powershell
uv run --project worker capturenote-worker
```

Diagnostics go to stderr. Standard output is reserved for protocol events.
