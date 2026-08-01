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
    create_llm_client,
    create_ocr_client,
    new_pending_job,
)
from .logging import SafeLogger
from .models import (
    CaptureRequest,
    ForegroundWindowContext,
    LlmRuntimeConfig,
    NormalizedBounds,
    OcrRuntimeConfig,
)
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


class EmptyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CancelPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)


class PreviewTemplatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template: str


class TestOcrPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    png_path: Path
    ocr: OcrRuntimeConfig


class TestLlmPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    llm: LlmRuntimeConfig


class PrepareCapturePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes_root: Path
    captured_at: datetime
    ocr_model: str = Field(min_length=1, max_length=256)
    llm_model: str = Field(min_length=1, max_length=256)
    selection_bounds: NormalizedBounds | None = None
    foreground_window: ForegroundWindowContext | None = None


class DiscardJobPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(min_length=6, max_length=64)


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
            if not line.endswith(b"\n"):
                await self._discard_line_remainder()
                await self.emit(
                    "", "error", code="message_too_large", message="message exceeds limit"
                )
                continue
            if len(line) - 1 > MAX_MESSAGE_BYTES:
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
                try:
                    cancel = CancelPayload.model_validate(request.payload)
                except ValidationError:
                    await self.emit(
                        request.request_id,
                        "error",
                        code="validation_error",
                        message="cancel payload validation failed",
                    )
                    continue
                task = self._tasks.get(cancel.request_id)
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

    @staticmethod
    async def _discard_line_remainder() -> None:
        while True:
            remainder = await asyncio.to_thread(sys.stdin.buffer.readline, MAX_MESSAGE_BYTES + 2)
            if not remainder or remainder.endswith(b"\n"):
                return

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
            EmptyPayload.model_validate(payload)
            return {"message": "pong"}
        if request.method == "get_settings":
            EmptyPayload.model_validate(payload)
            return self._settings.load().model_dump(mode="json")
        if request.method == "save_settings":
            settings = AppSettings.model_validate(payload)
            self._settings.save(settings)
            return {"saved": True}
        if request.method == "preview_template":
            preview = PreviewTemplatePayload.model_validate(payload)
            rendered = NoteTemplateRenderer.render(
                preview.template,
                {
                    "summary": "示例摘要",
                    "screenshot_file": "images/sample.png",
                    "screenshot_fullfile": "images/sample_screen.png",
                    "text_file": "texts/sample.txt",
                    "captured_at": "14:23",
                    "favicon": "![](images/context/avatar.png)",
                },
            )
            return {"preview": rendered}
        if request.method == "test_ocr":
            test_ocr = TestOcrPayload.model_validate(payload)
            started = time.perf_counter()
            client = create_ocr_client(test_ocr.ocr)
            try:
                document = await client.recognize(test_ocr.png_path)
            finally:
                await client.aclose()
            return {
                "duration_ms": round((time.perf_counter() - started) * 1000),
                "character_count": len(document.plain_text),
                "model": document.model,
                "provider_request_id": document.request_id,
            }
        if request.method == "test_llm":
            test_llm = TestLlmPayload.model_validate(payload)
            started = time.perf_counter()
            client = create_llm_client(test_llm.llm)
            try:
                summary = await client.summarize(
                    "项目测试：今天确认了发布日期，并安排明天检查清单。",
                    test_llm.prompt,
                )
            finally:
                await client.aclose()
            return {
                "duration_ms": round((time.perf_counter() - started) * 1000),
                "character_count": len(summary),
            }
        if request.method == "prepare_capture":
            prepare = PrepareCapturePayload.model_validate(payload)
            prepared = ArtifactPathPolicy().prepare(prepare.notes_root, prepare.captured_at)
            job = new_pending_job(
                job_id=prepared.job_id,
                captured_at=prepared.captured_at,
                ocr_model=prepare.ocr_model,
                llm_model=prepare.llm_model,
                screenshot_path=prepared.screenshot_path,
                context_screenshot_path=prepared.context_screenshot_path,
                text_path=prepared.text_path,
                context_text_path=prepared.context_text_path,
                note_path=prepared.note_path,
                selection_bounds=prepare.selection_bounds,
                foreground_window=prepare.foreground_window,
            )
            self._manifests.save(job)
            return prepared.model_dump(mode="json")
        if request.method == "list_pending_jobs":
            EmptyPayload.model_validate(payload)
            return {"jobs": [job.model_dump(mode="json") for job in self._manifests.list()]}
        if request.method == "discard_job":
            discard = DiscardJobPayload.model_validate(payload)
            self._manifests.discard(discard.job_id)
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
