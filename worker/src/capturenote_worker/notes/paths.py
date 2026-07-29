from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from capturenote_worker.models import PreparedCapture


class ArtifactPathPolicy:
    def __init__(self, id_factory: Callable[[], str] | None = None) -> None:
        self._id_factory = id_factory or (lambda: secrets.token_hex(3))

    def prepare(self, root: Path, captured_at: datetime) -> PreparedCapture:
        root = root.expanduser().resolve()
        images = root / "images"
        texts = root / "texts"
        root.mkdir(parents=True, exist_ok=True)
        images.mkdir(exist_ok=True)
        texts.mkdir(exist_ok=True)

        timestamp = captured_at.strftime("%Y-%m-%d_%H-%M-%S")
        for _ in range(100):
            job_id = self._id_factory().lower()
            if len(job_id) != 6 or not job_id.isalnum():
                raise ValueError("job ID factory must return six alphanumeric characters")
            screenshot = images / f"{timestamp}_{job_id}.png"
            text = texts / f"{timestamp}_{job_id}.txt"
            if not screenshot.exists() and not text.exists():
                return PreparedCapture(
                    job_id=job_id,
                    captured_at=captured_at,
                    screenshot_path=screenshot,
                    text_path=text,
                    note_path=root / f"{captured_at:%Y-%m-%d}.md",
                    screenshot_file=screenshot.relative_to(root).as_posix(),
                    text_file=text.relative_to(root).as_posix(),
                )
        raise FileExistsError("could not allocate a collision-free artifact name")
