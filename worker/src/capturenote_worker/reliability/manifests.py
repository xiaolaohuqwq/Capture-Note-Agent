from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

from capturenote_worker.local_data import local_data_root
from capturenote_worker.models import JobStage, PendingJob


class ManifestStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or local_data_root() / "jobs"

    def path_for(self, job_id: str) -> Path:
        return self.root / f"{job_id}.json"

    def save(self, job: PendingJob) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.path_for(job.job_id)
        temporary = target.with_suffix(f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(job.model_dump(mode="json"), stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)

    def load(self, job_id: str) -> PendingJob:
        return PendingJob.model_validate_json(self.path_for(job_id).read_text(encoding="utf-8"))

    def list(self) -> list[PendingJob]:
        if not self.root.exists():
            return []
        result: list[PendingJob] = []
        for path in sorted(self.root.glob("*.json")):
            result.append(PendingJob.model_validate_json(path.read_text(encoding="utf-8")))
        return result

    def transition(
        self, job: PendingJob, stage: JobStage, last_error: str | None = None
    ) -> PendingJob:
        updated = job.model_copy(
            update={"stage": stage, "updated_at": datetime.now(UTC), "last_error": last_error}
        )
        self.save(updated)
        return updated

    def discard(self, job_id: str) -> None:
        self.path_for(job_id).unlink(missing_ok=True)
