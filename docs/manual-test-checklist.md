# Manual acceptance checklist

Record the Windows build, display layout/scaling, provider contract, and result for every item. Do not mark an item complete from a compile-only check.

## Windows 10 integration gate

- [ ] Packaged app launches and closes normally on Windows 10 build 19045.
- [ ] `ms-screenclip:` opens the region-selection overlay.
- [ ] Completing a selection produces a new clipboard bitmap observed by CaptureNote.
- [ ] Canceling selection creates no artifact and does not treat old clipboard content as a capture.
- [ ] Capture works on every monitor and at the real 100%, 150%, and 200% DPI configurations.
- [ ] CaptureNote never clears or replaces prior clipboard content.
- [ ] Default hotkey works while the window is hidden and unregisters on explicit exit.
- [ ] A conflicting replacement hotkey reports the conflict and retains the previous registration.
- [ ] Tray Open, Capture, and Exit work; window close hides instead of exiting.
- [ ] A second app instance activates the existing instance without creating another tray icon/hotkey.
- [ ] FolderPicker selects and creates a notes path containing spaces and Chinese characters.

## Provider and pipeline acceptance

- [ ] The actual OCR provider, documentation URL, authentication, endpoints, limits, and sanitized fixtures are recorded in `docs/api-contracts/README.md`.
- [ ] PP-OCRv6 produces and preserves a UTF-8 OCR text file from harmless input.
- [ ] PaddleOCR-VL-1.6 produces and preserves a UTF-8 OCR text file from harmless input.
- [ ] DeepSeek and one custom OpenAI-compatible provider pass the harmless Test LLM action.
- [ ] Network loss, invalid OCR key, invalid LLM key, HTTP 429, and timeout show actionable redacted errors.
- [ ] A forced failure after screenshot save preserves the PNG and leaves a retryable job.
- [ ] A forced failure after OCR save preserves PNG/TXT and retry skips OCR.
- [ ] A forced crash immediately after append does not duplicate the Markdown entry on retry.
- [ ] Generated Markdown has forward-slash relative links and renders its image in the real editor.
- [ ] Worker stdout is JSONL-only and logs/stderr contain no key, OCR text, prompt, screenshot bytes, or summary.

## UI and portable release

- [ ] Fresh launch with no settings presents a clear setup path.
- [ ] The interface has no tab control; left navigation switches between Capture and Settings without overlapping content.
- [ ] Simplified Chinese and English are the only language choices, switch immediately, and persist after restart.
- [ ] Keyboard navigation, screen-reader labels, visible focus, light/dark/high-contrast themes, and text wrapping are usable.
- [ ] UI remains usable without overlap at 100%, 150%, and 200% scaling.
- [ ] Windows Credential Manager persists both keys across an app restart.
- [ ] Worker starts and handles cancellation/failure without opening a console window.
- [ ] The x64 ZIP runs after extraction without installing a certificate, .NET, Python, or `uv`.
- [ ] The portable runtime retains minimum Windows version `10.0.17763.0` and uses no unguarded Windows 11-only API.
- [ ] The portable app completes a harmless end-to-end capture using its bundled worker.
- [ ] The portable app still works when Python, `uv`, the repository, and development `.venv` are absent from `PATH`.
- [ ] Deleting the portable app folder leaves the user-selected notes directory intact.
