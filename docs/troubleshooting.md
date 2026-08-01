# Troubleshooting

## Capture overlay does not open

Confirm the app was fully extracted on Windows 10 build 17763 or later and that `ms-screenclip:` opens from the Run dialog. Do not run `CaptureNoteAgent.exe` from inside the ZIP or separate it from the adjacent `app` directory. CaptureNoteAgent times out without changing notes when no new clipboard bitmap arrives.

## Shortcut does not register

Choose another combination containing Ctrl, Alt, Shift, or Win plus one letter, number, or function key. CaptureNoteAgent tests the new registration before releasing the old one.

## Provider request fails

Use the exact complete OCR URL, authentication scheme, LLM Base URL, and model ID. Custom LLM providers that require `/v1` need it included in Base URL. A 401/403 means the configured credential was rejected; 429 means the provider rate limit was reached.

## Retry behavior

Pending jobs appear after restart. Retry preserves existing PNG/TXT artifacts and checks the local append completion record before writing the daily note. Discard removes only recovery metadata.
