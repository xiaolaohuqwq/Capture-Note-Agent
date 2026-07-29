from __future__ import annotations

import asyncio
import os
from pathlib import Path


class NoteWriter:
    _lock = asyncio.Lock()

    @staticmethod
    def marker(job_id: str) -> str:
        return f"<!-- capturenote:{job_id} -->"

    async def contains(self, note_path: Path, job_id: str) -> bool:
        if not note_path.exists():
            return False
        marker = self.marker(job_id)
        content = await asyncio.to_thread(note_path.read_text, encoding="utf-8")
        return marker in content

    async def append(self, note_path: Path, job_id: str, rendered_entry: str) -> bool:
        async with self._lock:
            if await self.contains(note_path, job_id):
                return False
            note_path.parent.mkdir(parents=True, exist_ok=True)
            non_empty = note_path.exists() and note_path.stat().st_size > 0
            entry = rendered_entry.rstrip() + "\n\n" + self.marker(job_id) + "\n"
            prefix = "\n" if non_empty else ""

            def write() -> None:
                with note_path.open("a", encoding="utf-8", newline="\n") as stream:
                    stream.write(prefix + entry)
                    stream.flush()
                    os.fsync(stream.fileno())

            await asyncio.to_thread(write)
            return True
