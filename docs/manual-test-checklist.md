# Manual acceptance checklist

Record the Windows build, display layout/scaling, provider contract, and result for every item. Do not mark an item complete from a compile-only check.

## Windows 10 integration gate

- [ ] Portable app launches and closes normally on Windows 10 build 19045.
- [ ] `ms-screenclip:` opens the region-selection overlay.
- [ ] Completing a selection produces a new clipboard bitmap observed by CaptureNoteAgent.
- [ ] The first capture after a cold app start succeeds without requiring a second attempt.
- [ ] The thin progress bar below the four stages advances through 25%, 50%, 75%, and 100% without resizing the layout.
- [ ] Starting capture minimizes the window; completing a selection immediately restores it with a processing state before provider work begins.
- [ ] Canceling selection creates no artifact and does not treat old clipboard content as a capture.
- [ ] Capture works on every monitor and at the real 100%, 150%, and 200% DPI configurations.
- [ ] CaptureNoteAgent never clears or replaces prior clipboard content.
- [ ] Default hotkey works while the app is running and unregisters when the window closes.
- [ ] A conflicting replacement hotkey reports the conflict and retains the previous registration.
- [ ] Closing the window exits both the app and its bundled worker.
- [ ] A second app instance activates the existing instance without creating another window or hotkey.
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
- [ ] Rendered `captured_at` values use `HH:mm`, and Markdown contains no `capturenote` metadata comment.
- [ ] Generated Markdown has forward-slash relative links and renders its image in the real editor.
- [ ] Worker stdout is JSONL-only and logs/stderr contain no key, OCR text, prompt, screenshot bytes, or summary.

## UI and portable release

- [ ] Fresh launch with no settings presents a clear setup path.
- [ ] The interface has no tab control; the Settings command and Back button switch views without overlapping content.
- [ ] Settings keeps Back, page title, and Save settings visible above the independently scrolling form.
- [ ] OCR model and authentication choices show only fields that apply to the current selection.
- [ ] The shortcut field records a pressed modifier-plus-key combination and cannot accept arbitrary text.
- [ ] OCR uses one complete URL field; built-in modes dim the fixed URL and authentication, while Custom enables them and keeps the API key editable.
- [ ] Summary settings have no provider selector or timeout field, and provider requests use a 60-second timeout.
- [ ] Simplified Chinese and English are the only language choices, switch immediately, and persist after restart.
- [ ] Validation warnings and operational errors use the selected interface language without leaking raw messages from another language.
- [ ] Keyboard navigation, screen-reader labels, visible focus, light/dark/high-contrast themes, and text wrapping are usable.
- [ ] UI remains usable without overlap at 100%, 150%, and 200% scaling.
- [ ] Windows Credential Manager persists both keys across an app restart.
- [ ] Worker starts and handles cancellation/failure without opening a console window.
- [ ] The x64 ZIP runs after extraction without installing a certificate, .NET, Python, or `uv`.
- [ ] The portable runtime retains minimum Windows version `10.0.17763.0` and uses no unguarded Windows 11-only API.
- [ ] The portable app completes a harmless end-to-end capture using its bundled worker.
- [ ] The portable app still works when Python, `uv`, the repository, and development `.venv` are absent from `PATH`.
- [ ] Deleting the portable app folder leaves the user-selected notes directory intact.
