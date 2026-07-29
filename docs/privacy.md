# Privacy

Screenshots, normalized OCR text, and generated notes are stored in the notes directory selected by the user. OCR receives the screenshot. For the default AI Studio configuration, the screenshot is uploaded as a hosted asynchronous job and canceling local polling may not cancel that remote job. The configured LLM receives normalized OCR text, never the screenshot. Both services may retain data according to their own terms.

API keys live in Windows Credential Manager under the current Windows user. Settings and metadata-only pending-job manifests live under `%LocalAppData%\CaptureNote`. Manifests never contain screenshot bytes, OCR text, summaries, prompts, or credentials. Logs must not contain those values either.

Deleting CaptureNote's portable application folder does not delete the selected notes directory. Discarding a pending job removes only its manifest and preserves user artifacts.
