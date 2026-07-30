from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from pathlib import Path

from capturenote_worker.local_data import local_data_root


class NoteWriter:
    _lock = asyncio.Lock()

    def __init__(self, completion_root: Path | None = None) -> None:
        self.completion_root = completion_root or local_data_root() / "completed-note-writes"

    def _completion_path(self, job_id: str) -> Path:
        return self.completion_root / f"{job_id}.json"

    async def contains(self, note_path: Path, job_id: str) -> bool:
        completion_path = self._completion_path(job_id)
        if not note_path.exists() or not completion_path.exists():
            return False

        def verify() -> bool:
            record = json.loads(completion_path.read_text(encoding="utf-8"))
            if Path(record["note_path"]).resolve() != note_path.resolve():
                return False
            with note_path.open("rb") as stream:
                stream.seek(record["offset"])
                content = stream.read(record["length"])
            return (
                len(content) == record["length"]
                and hashlib.sha256(content).hexdigest() == record["sha256"]
            )

        return await asyncio.to_thread(verify)

    async def append(self, note_path: Path, job_id: str, rendered_entry: str) -> bool:
        async with self._lock:
            if await self.contains(note_path, job_id):
                return False
            note_path.parent.mkdir(parents=True, exist_ok=True)

            def write() -> None:
                offset = note_path.stat().st_size if note_path.exists() else 0
                prefix = b""
                if offset:
                    with note_path.open("rb") as existing:
                        existing.seek(max(0, offset - 2))
                        ending = existing.read()
                    prefix = (
                        b""
                        if ending.endswith(b"\n\n")
                        else (b"\n" if ending.endswith(b"\n") else b"\n\n")
                    )
                entry = prefix + (rendered_entry.rstrip() + "\n").encode("utf-8")

                completion_path = self._completion_path(job_id)
                if completion_path.exists():
                    previous = json.loads(completion_path.read_text(encoding="utf-8"))
                    if note_path.exists() and note_path.stat().st_size != previous["offset"]:
                        raise RuntimeError("cannot safely retry an incomplete note append")

                self.completion_root.mkdir(parents=True, exist_ok=True)
                temporary = completion_path.with_suffix(f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
                record = {
                    "schema_version": 1,
                    "note_path": str(note_path.resolve()),
                    "offset": offset,
                    "length": len(entry),
                    "sha256": hashlib.sha256(entry).hexdigest(),
                }
                with temporary.open("x", encoding="utf-8", newline="\n") as stream:
                    json.dump(record, stream, ensure_ascii=False, indent=2)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, completion_path)

                with note_path.open("ab") as stream:
                    stream.write(entry)
                    stream.flush()
                    os.fsync(stream.fileno())

            await asyncio.to_thread(write)
            return True

    async def forget(self, job_id: str) -> None:
        await asyncio.to_thread(self._completion_path(job_id).unlink, missing_ok=True)
