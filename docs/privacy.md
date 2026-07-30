# Privacy

Screenshots, normalized OCR text, and generated notes are stored in the notes directory selected by the user. OCR receives the screenshot. For the default AI Studio configuration, the screenshot is uploaded as a hosted asynchronous job and canceling local polling may not cancel that remote job. The configured LLM receives normalized OCR text, never the screenshot. Both services may retain data according to their own terms.

API keys live in Windows Credential Manager under the current Windows user. Settings, pending-job manifests, and note-append completion records remain under the compatibility path `%LocalAppData%\CaptureNote`. Recovery metadata contains paths, offsets, lengths, hashes, and job state, never screenshot bytes, OCR text, summaries, prompts, or credentials. Logs must not contain those values either.

Deleting CaptureNoteAgent's portable application folder does not delete the selected notes directory. Discarding a pending job removes only its manifest and preserves user artifacts.
