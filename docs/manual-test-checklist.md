# Manual acceptance checklist

- [ ] Packaged app launches and closes on Windows 10 build 19045.
- [ ] GUI and global-hotkey capture open the region-selection overlay.
- [ ] Cancel produces no artifact; selection produces a new clipboard bitmap.
- [ ] Capture works on every monitor at 100%, 150%, and 200% scaling.
- [ ] Existing clipboard content is not cleared or replaced by the app.
- [ ] Tray Open, Capture, and Exit work; close hides the app.
- [ ] Hotkey conflict retains the previous registration and exit unregisters it.
- [ ] FolderPicker accepts a path with spaces and Chinese characters.
- [ ] Both OCR modes and both LLM provider modes pass harmless live tests.
- [ ] Invalid credentials, 429, timeout, and network loss show redacted errors.
- [ ] Retry preserves artifacts and never duplicates an appended entry.
- [ ] Packaged x64 app runs without Python, `uv`, or repository files on PATH.
