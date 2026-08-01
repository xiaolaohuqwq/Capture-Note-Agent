from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from contextlib import suppress
from pathlib import Path
from typing import cast

from pydantic import BaseModel, ConfigDict

from capturenote_worker.local_data import local_data_root
from capturenote_worker.models import ScheduleCommandConfig


class ScheduleActionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: str
    succeeded: bool | None = None
    error: str = ""


class ScheduleCommandRunner:
    def __init__(self, receipt_root: Path | None = None) -> None:
        self.receipt_root = receipt_root or local_data_root() / "completed-schedule-actions"

    async def run(
        self,
        job_id: str,
        message: str,
        config: ScheduleCommandConfig,
    ) -> ScheduleActionResult:
        if not message.strip():
            return ScheduleActionResult(status="not_detected")
        if not config.enabled:
            return ScheduleActionResult(status="disabled")
        if config.mode == "Graph":
            return ScheduleActionResult(status="host_required")

        try:
            arguments = _render_command(config.command_template, message.strip())
        except ValueError:
            return ScheduleActionResult(
                status="failed", succeeded=False, error="command_template_invalid"
            )
        fingerprint = hashlib.sha256(
            (config.command_template + "\0" + message.strip()).encode("utf-8")
        ).hexdigest()
        if await asyncio.to_thread(self._has_receipt, job_id):
            return ScheduleActionResult(status="completed", succeeded=True)

        try:
            process = await asyncio.create_subprocess_exec(
                *arguments,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(process.wait(), timeout=config.timeout_seconds)
            except TimeoutError:
                process.kill()
                await process.wait()
                return ScheduleActionResult(
                    status="failed", succeeded=False, error="command_timeout"
                )
        except (FileNotFoundError, PermissionError, OSError):
            return ScheduleActionResult(
                status="failed", succeeded=False, error="command_start_failed"
            )

        if process.returncode != 0:
            return ScheduleActionResult(
                status="failed", succeeded=False, error=f"command_exit_{process.returncode}"
            )

        await asyncio.to_thread(self._write_receipt, job_id, fingerprint)
        return ScheduleActionResult(status="completed", succeeded=True)

    def _has_receipt(self, job_id: str) -> bool:
        path = self.receipt_root / f"{job_id}.json"
        if not path.exists():
            return False
        try:
            value: object = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(value, dict):
            return False
        fingerprint = cast(dict[object, object], value).get("fingerprint")
        return isinstance(fingerprint, str) and bool(fingerprint)

    def _write_receipt(self, job_id: str, fingerprint: str) -> None:
        self.receipt_root.mkdir(parents=True, exist_ok=True)
        target = self.receipt_root / f"{job_id}.json"
        temporary = target.with_suffix(f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump({"fingerprint": fingerprint}, stream, ensure_ascii=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)

    def forget(self, job_id: str) -> None:
        with suppress(OSError):
            (self.receipt_root / f"{job_id}.json").unlink(missing_ok=True)


def _render_command(template: str, message: str) -> list[str]:
    try:
        value: object = json.loads(template)
    except json.JSONDecodeError as exc:
        raise ValueError("schedule command template must be a JSON array") from exc
    if not isinstance(value, list):
        raise ValueError("schedule command template must contain 1 to 32 string arguments")
    values = cast(list[object], value)
    if not 1 <= len(values) <= 32 or not all(isinstance(item, str) and item for item in values):
        raise ValueError("schedule command template must contain 1 to 32 string arguments")
    raw = cast(list[str], values)
    if not any("{{message}}" in item for item in raw):
        raise ValueError("schedule command template must contain {{message}}")
    if any(
        "{{" in item.replace("{{message}}", "") or "}}" in item.replace("{{message}}", "")
        for item in raw
    ):
        raise ValueError("schedule command template only supports {{message}}")
    return [item.replace("{{message}}", message) for item in raw]
