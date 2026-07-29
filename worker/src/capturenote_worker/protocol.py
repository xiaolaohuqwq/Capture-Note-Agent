from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .coordinator import (
    CaptureJobCoordinator,
    _create_llm_client,
    _create_ocr_client,
    new_pending_job,
)
from .logging import SafeLogger
from .models import CaptureRequest
from .notes import ArtifactPathPolicy, NoteTemplateRenderer
from .reliability import ManifestStore
from .settings import AppSettings, SettingsStore

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 1_048_576


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    request_id: str = Field(min_length=1, max_length=128)
    method: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any]


class WorkerServer:
    def __init__(self) -> None:
        self._write_lock = asyncio.Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._manifests = ManifestStore()
        self._coordinator = CaptureJobCoordinator(self._manifests)
        self._settings = SettingsStore()
        self._logger = SafeLogger()

    async def run(self) -> None:
        await self.emit("", "ready", payload={"protocol_version": PROTOCOL_VERSION})
        while True:
            line = await asyncio.to_thread(sys.stdin.buffer.readline, MAX_MESSAGE_BYTES + 2)
            if not line:
                break
            if len(line) > MAX_MESSAGE_BYTES or not line.endswith(b"\n"):
                await self.emit(
                    "", "error", code="message_too_large", message="message exceeds limit"
                )
                continue
            try:
                raw = json.loads(line)
                request = Request.model_validate(raw)
            except (json.JSONDecodeError, ValidationError) as exc:
                await self.emit(
                    "", "error", code="invalid_request", message=_validation_message(exc)
                )
                continue
            if request.version != PROTOCOL_VERSION:
                await self.emit(
                    request.request_id,
                    "error",
                    code="unsupported_version",
                    message=f"protocol version {request.version} is not supported",
                )
                continue
            if request.method == "cancel":
                target = request.payload.get("request_id")
                task = self._tasks.get(str(target))
                if task is not None:
                    task.cancel()
                await self.emit(
                    request.request_id, "result", payload={"cancelled": task is not None}
                )
                continue
            if request.request_id in self._tasks:
                await self.emit(
                    request.request_id,
                    "error",
                    code="duplicate_request_id",
                    message="request ID is already active",
                )
                continue
            task = asyncio.create_task(self._dispatch(request))
            self._tasks[request.request_id] = task
            task.add_done_callback(lambda _task, rid=request.request_id: self._tasks.pop(rid, None))
        await asyncio.gather(*list(self._tasks.values()), return_exceptions=True)

    async def _dispatch(self, request: Request) -> None:
        try:
            payload = await self._handle(request)
            await self.emit(request.request_id, "result", payload=payload)
        except asyncio.CancelledError:
            await self.emit(request.request_id, "cancelled", message="request cancelled")
        except Exception as exc:
            print(f"worker error category={type(exc).__name__}", file=sys.stderr, flush=True)
            self._logger.write(type(exc).__name__, request_id=request.request_id)
            await self.emit(
                request.request_id,
                "error",
                code=_error_code(exc),
                message=_public_error(exc),
            )

    async def _handle(self, request: Request) -> dict[str, object]:
        payload = request.payload
        if request.method == "ping":
            return {"message": "pong"}
        if request.method == "get_settings":
            return self._settings.load().model_dump(mode="json")
        if request.method == "save_settings":
            settings = AppSettings.model_validate(payload)
            self._settings.save(settings)
            return {"saved": True}
        if request.method == "preview_template":
            rendered = NoteTemplateRenderer.render(
                str(payload["template"]),
                {
                    "summary": "示例摘要",
                    "screenshot_file": "images/sample.png",
                    "text_file": "texts/sample.txt",
                    "captured_at": "2026-07-30 14:23:55",
                    "ocr_model": "PP-OCRv6",
                },
            )
            return {"preview": rendered}
        if request.method == "test_ocr":
            started = time.perf_counter()
            client = _create_ocr_client(dict(payload["ocr"]))
            try:
                document = await client.recognize(Path(str(payload["png_path"])))
            finally:
                await client.aclose()
            return {
                "duration_ms": round((time.perf_counter() - started) * 1000),
                "character_count": len(document.plain_text),
                "model": document.model,
                "provider_request_id": document.request_id,
            }
        if request.method == "test_llm":
            started = time.perf_counter()
            client = _create_llm_client(dict(payload["llm"]))
            try:
                summary = await client.summarize(
                    "项目测试：今天确认了发布日期，并安排明天检查清单。",
                    str(payload["prompt"]),
                )
            finally:
                await client.aclose()
            return {
                "duration_ms": round((time.perf_counter() - started) * 1000),
                "character_count": len(summary),
            }
        if request.method == "prepare_capture":
            captured_at = datetime.fromisoformat(str(payload["captured_at"]))
            prepared = ArtifactPathPolicy().prepare(Path(str(payload["notes_root"])), captured_at)
            job = new_pending_job(
                job_id=prepared.job_id,
                captured_at=prepared.captured_at,
                ocr_model=str(payload["ocr_model"]),
                llm_model=str(payload["llm_model"]),
                screenshot_path=prepared.screenshot_path,
                text_path=prepared.text_path,
                note_path=prepared.note_path,
            )
            self._manifests.save(job)
            return prepared.model_dump(mode="json")
        if request.method == "list_pending_jobs":
            return {"jobs": [job.model_dump(mode="json") for job in self._manifests.list()]}
        if request.method == "discard_job":
            self._manifests.discard(str(payload["job_id"]))
            return {"discarded": True}
        if request.method == "run_capture":
            capture = CaptureRequest.model_validate(payload)

            async def progress(event_type: str, value: dict[str, object]) -> None:
                await self.emit(request.request_id, event_type, payload=value)

            result = await self._coordinator.run(capture, progress)
            return result.model_dump(mode="json")
        raise ValueError(f"unknown method: {request.method}")

    async def emit(self, request_id: str, event_type: str, **values: object) -> None:
        event = {
            "version": PROTOCOL_VERSION,
            "request_id": request_id,
            "type": event_type,
            **values,
        }
        encoded = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
        async with self._write_lock:
            sys.stdout.write(encoded + "\n")
            sys.stdout.flush()


def _validation_message(exc: Exception) -> str:
    return (
        "malformed JSON" if isinstance(exc, json.JSONDecodeError) else "request validation failed"
    )


def _error_code(exc: Exception) -> str:
    if isinstance(exc, ValueError):
        return "validation_error"
    if isinstance(exc, FileNotFoundError):
        return "file_not_found"
    if isinstance(exc, PermissionError):
        return "access_denied"
    return "operation_failed"


def _public_error(exc: Exception) -> str:
    message = str(exc)
    lowered = message.lower()
    if any(token in lowered for token in ("api_key", "authorization", "bearer ", "base64")):
        return "operation failed; see the redacted error category"
    return message[:500] or type(exc).__name__
