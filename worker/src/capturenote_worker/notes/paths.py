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
        context_assets = images / "context"
        root.mkdir(parents=True, exist_ok=True)
        images.mkdir(exist_ok=True)
        texts.mkdir(exist_ok=True)
        context_assets.mkdir(exist_ok=True)

        timestamp = captured_at.strftime("%Y-%m-%d_%H-%M-%S")
        for _ in range(100):
            job_id = self._id_factory().lower()
            if len(job_id) != 6 or not job_id.isalnum():
                raise ValueError("job ID factory must return six alphanumeric characters")
            screenshot = images / f"{timestamp}_{job_id}.png"
            context_screenshot = images / f"{timestamp}_{job_id}_screen.png"
            text = texts / f"{timestamp}_{job_id}.txt"
            context_text = texts / f"{timestamp}_{job_id}_screen.md"
            if not any(
                path.exists() for path in (screenshot, context_screenshot, text, context_text)
            ):
                return PreparedCapture(
                    job_id=job_id,
                    captured_at=captured_at,
                    screenshot_path=screenshot,
                    context_screenshot_path=context_screenshot,
                    text_path=text,
                    context_text_path=context_text,
                    note_path=root / f"{captured_at:%Y-%m-%d}.md",
                    screenshot_file=screenshot.relative_to(root).as_posix(),
                    context_screenshot_file=context_screenshot.relative_to(root).as_posix(),
                    text_file=text.relative_to(root).as_posix(),
                    context_text_file=context_text.relative_to(root).as_posix(),
                    context_assets_directory=context_assets,
                )
        raise FileExistsError("could not allocate a collision-free artifact name")
