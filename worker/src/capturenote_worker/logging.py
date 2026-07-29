from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .local_data import local_data_root


class SafeLogger:
    def __init__(
        self, root: Path | None = None, *, max_files: int = 5, max_bytes: int = 1_000_000
    ) -> None:
        self.root = root or local_data_root() / "logs"
        self.max_files = max_files
        self.max_bytes = max_bytes

    def write(
        self,
        category: str,
        *,
        request_id: str = "",
        stage: str | None = None,
        status: int | None = None,
        duration_ms: int | None = None,
        retry_count: int | None = None,
    ) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        now = datetime.now(UTC)
        path = self.root / f"capturenote-{now:%Y-%m-%d}.jsonl"
        if path.exists() and path.stat().st_size >= self.max_bytes:
            path = self.root / f"capturenote-{now:%Y-%m-%d-%H%M%S}.jsonl"
        record = {
            "at": now.isoformat(),
            "category": category[:80],
            "request": hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:12]
            if request_id
            else None,
            "stage": stage,
            "status": status,
            "duration_ms": duration_ms,
            "retry_count": retry_count,
        }
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n")
        self._prune(now)

    def _prune(self, now: datetime) -> None:
        files = sorted(self.root.glob("capturenote-*.jsonl"), key=lambda item: item.stat().st_mtime)
        cutoff = now - timedelta(days=7)
        for path in files:
            modified = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            if modified < cutoff:
                path.unlink(missing_ok=True)
        remaining = sorted(
            self.root.glob("capturenote-*.jsonl"), key=lambda item: item.stat().st_mtime
        )
        for path in remaining[: -self.max_files]:
            path.unlink(missing_ok=True)
