# Manual acceptance checklist

Record the Windows build, display layout/scaling, provider contract, and result for every item. Do not mark an item complete from a compile-only check.

## Windows 10 integration gate

- [ ] Portable app launches and closes normally on Windows 10 build 19045.
- [ ] `ms-screenclip:` opens the region-selection overlay.
- [ ] Completing a selection produces a new clipboard bitmap observed by CaptureNoteAgent.
- [ ] The first capture after a cold app start succeeds without requiring a second attempt.
- [ ] The thin progress bar below the four stages advances through 25%, 50%, 75%, and 100% without resizing the layout.
- [ ] Starting capture minimizes the window; completing a selection immediately restores it with a processing state before provider work begins.
- [ ] The configured minimize delay elapses before the full virtual desktop is captured, and no CaptureNoteAgent minimize animation appears in the context image.
- [ ] One action writes both a full-screen context PNG and a selected-region PNG with the expected content on single- and multi-monitor layouts.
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
- [ ] A selected chat message is classified as Chat when a browser is visible behind the foreground messaging window; a selected web passage is classified as Web and uses only the URL visible in that browser window.
- [ ] PaddleOCR-VL structured `header` block content is preserved so a visible HTTP(S) browser URL reaches the Web scene decision.
- [ ] `favicon` renders as `![](path)` for a chat avatar, `[url](URL)` for Web with a recognized URL, and an empty string otherwise.
- [ ] PaddleOCR-VL image assets are stored under `images/context/`, and generated template paths resolve to real files.
- [ ] A capture with no schedule message makes no Microsoft Graph or custom-command request and shows no schedule warning.
- [ ] Device-code login works for an allowed personal or organizational Microsoft account without a client secret, and sign-out removes the local authorization.
- [ ] A schedule fixture creates one task in the default Microsoft To Do list; denied permission, expired authorization, HTTP 429, and network failure report a localized warning without losing the note.
- [ ] Reusing a successfully completed Graph job ID does not create a duplicate Microsoft To Do task.
- [ ] Custom mode passes exactly one `message` value to the configured command, reports command failure without losing the note, and does not execute shell metacharacters.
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
- [ ] Selection OCR and full-screen context OCR appear as two clearly separated settings groups, each with its own URL, authentication, API key, and test action.
- [ ] Selection OCR offers only PP-OCRv6 and Custom; full-screen OCR offers only PaddleOCR-VL-1.6 and Custom.
- [ ] Built-in OCR modes lock URL and authentication while keeping API key editable; full-screen capture delay remains editable in both modes.
- [ ] The shortcut field records a pressed modifier-plus-key combination and cannot accept arbitrary text.
- [ ] Each OCR service uses one complete URL field; built-in selection modes dim their fixed URL and authentication, while Custom enables them and keeps the API key editable.
- [ ] Full-screen OCR URL, authentication, API key, and capture delay persist, validate in the selected language, and remain usable at supported scaling levels.
- [ ] Schedule action is on by default with Graph selected; Client ID and login controls are shown only in Graph mode, tenant is fixed to `common`, and the command template is shown and validated only in Custom mode.
- [ ] The device code has a working copy button with a localized tooltip and confirmation.
- [ ] Summary settings have no provider selector or timeout field, and provider requests use a 60-second timeout.
- [ ] Simplified Chinese and English are the only language choices, switch immediately, and persist after restart.
- [ ] Validation warnings and operational errors use the selected interface language without leaking raw messages from another language.
- [ ] Keyboard navigation, screen-reader labels, visible focus, light/dark/high-contrast themes, and text wrapping are usable.
- [ ] UI remains usable without overlap at 100%, 150%, and 200% scaling.
- [ ] Windows Credential Manager persists the selection OCR, full-screen OCR, LLM keys, and Graph refresh token independently across an app restart.
- [ ] Worker starts and handles cancellation/failure without opening a console window.
- [ ] The x64 ZIP runs after extraction without installing a certificate, .NET, Python, or `uv`.
- [ ] The portable runtime retains minimum Windows version `10.0.17763.0` and uses no unguarded Windows 11-only API.
- [ ] The portable app completes a harmless end-to-end capture using its bundled worker.
- [ ] The portable app still works when Python, `uv`, the repository, and development `.venv` are absent from `PATH`.
- [ ] Deleting the portable app folder leaves the user-selected notes directory intact.
