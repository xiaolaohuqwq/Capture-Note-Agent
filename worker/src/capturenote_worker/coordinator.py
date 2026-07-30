from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

from .http import ProviderError
from .llm import OpenAiCompatibleClient
from .logging import SafeLogger
from .models import (
    CaptureRequest,
    CaptureResult,
    JobStage,
    LlmRuntimeConfig,
    OcrDocument,
    OcrMode,
    OcrRuntimeConfig,
    PendingJob,
)
from .notes import NoteTemplateRenderer, NoteWriter
from .ocr import PaddleOcrVl16Client, PpOcrV6Client
from .reliability import ManifestStore

EventSink = Callable[[str, dict[str, object]], Awaitable[None]]


class CaptureJobCoordinator:
    _lock = asyncio.Lock()

    def __init__(self, manifests: ManifestStore | None = None) -> None:
        self.manifests = manifests or ManifestStore()
        self.writer = NoteWriter(self.manifests.root.parent / "completed-note-writes")

    async def run(self, request: CaptureRequest, emit: EventSink) -> CaptureResult:
        if self._lock.locked():
            raise RuntimeError("another capture job is already processing")
        async with self._lock:
            job = self.manifests.load(request.job_id)
            try:
                return await self._run(job, request, emit)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                current = self.manifests.load(request.job_id)
                self.manifests.transition(current, current.stage, _safe_error(exc))
                raise

    async def _run(
        self, job: PendingJob, request: CaptureRequest, emit: EventSink
    ) -> CaptureResult:
        if await self.writer.contains(job.note_path, job.job_id):
            self.manifests.discard(job.job_id)
            await self.writer.forget(job.job_id)
            return CaptureResult(
                job_id=job.job_id,
                summary="",
                screenshot_path=job.screenshot_path,
                text_path=job.text_path,
                note_path=job.note_path,
            )

        if not job.screenshot_path.exists():
            raise FileNotFoundError(f"saved screenshot is missing: {job.screenshot_path}")
        if job.stage == JobStage.CAPTURED:
            job = self.manifests.transition(job, JobStage.IMAGE_SAVED)
        await emit("progress", {"stage": JobStage.IMAGE_SAVED.value})

        durable_text_exists = job.text_path.exists() and job.stage in {
            JobStage.OCR_COMPLETED,
            JobStage.TEXT_SAVED,
            JobStage.LLM_COMPLETED,
        }
        if durable_text_exists:
            plain_text = await asyncio.to_thread(job.text_path.read_text, encoding="utf-8")
            document = OcrDocument(
                plain_text=plain_text.rstrip(),
                blocks=[],
                model=job.ocr_model,
            )
            if job.stage == JobStage.OCR_COMPLETED:
                job = self.manifests.transition(job, JobStage.TEXT_SAVED)
            await emit("progress", {"stage": JobStage.TEXT_SAVED.value})
        else:
            ocr_config = request.ocr
            ocr_client = create_ocr_client(ocr_config)
            try:
                document = await ocr_client.recognize(job.screenshot_path)
            finally:
                await ocr_client.aclose()
            if not document.plain_text.strip():
                raise ValueError("OCR provider returned an empty successful result")
            job = self.manifests.transition(job, JobStage.OCR_COMPLETED)
            await emit("progress", {"stage": JobStage.OCR_COMPLETED.value})

            await _atomic_text_write(job.text_path, document.plain_text)
            job = self.manifests.transition(job, JobStage.TEXT_SAVED)
            await emit("progress", {"stage": JobStage.TEXT_SAVED.value})

        if len(document.plain_text) > request.max_ocr_characters_for_llm:
            raise ValueError("OCR text exceeds the configured LLM character limit")
        llm = create_llm_client(request.llm)
        try:
            summary = await llm.summarize(document.plain_text, request.prompt)
        finally:
            await llm.aclose()
        job = self.manifests.transition(job, JobStage.LLM_COMPLETED)
        await emit("progress", {"stage": JobStage.LLM_COMPLETED.value})

        rendered = NoteTemplateRenderer.render(
            request.note_template,
            {
                "summary": summary,
                "screenshot_file": job.screenshot_path.relative_to(job.note_path.parent).as_posix(),
                "text_file": job.text_path.relative_to(job.note_path.parent).as_posix(),
                "captured_at": job.captured_at.astimezone().strftime("%H:%M"),
                "ocr_model": document.model,
            },
        )
        await self.writer.append(job.note_path, job.job_id, rendered)
        self.manifests.transition(job, JobStage.NOTE_APPENDED)
        self.manifests.discard(job.job_id)
        await self.writer.forget(job.job_id)
        await emit("progress", {"stage": JobStage.NOTE_APPENDED.value})
        return CaptureResult(
            job_id=job.job_id,
            summary=summary,
            screenshot_path=job.screenshot_path,
            text_path=job.text_path,
            note_path=job.note_path,
        )


async def _atomic_text_write(path: Path, value: str) -> None:
    def write() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(value.rstrip() + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.rename(temporary, path)

    await asyncio.to_thread(write)


def create_ocr_client(config: OcrRuntimeConfig) -> PpOcrV6Client | PaddleOcrVl16Client:
    if config.mode == OcrMode.PADDLE_OCR_VL_16:
        return PaddleOcrVl16Client(
            base_url=str(config.base_url),
            endpoint=config.endpoint,
            api_key=config.api_key,
            auth_scheme=config.auth_scheme,
            timeout_seconds=config.timeout_seconds,
            logger=SafeLogger(),
        )
    return PpOcrV6Client(
        base_url=str(config.base_url),
        endpoint=config.endpoint,
        api_key=config.api_key,
        auth_scheme=config.auth_scheme,
        timeout_seconds=config.timeout_seconds,
        logger=SafeLogger(),
    )


def create_llm_client(config: LlmRuntimeConfig) -> OpenAiCompatibleClient:
    return OpenAiCompatibleClient(
        base_url=str(config.base_url),
        api_key=config.api_key,
        model=config.model,
        timeout_seconds=config.timeout_seconds,
        logger=SafeLogger(),
    )


def new_pending_job(
    *,
    job_id: str,
    captured_at: datetime,
    ocr_model: str,
    llm_model: str,
    screenshot_path: Path,
    text_path: Path,
    note_path: Path,
) -> PendingJob:
    now = datetime.now(UTC)
    return PendingJob(
        job_id=job_id,
        captured_at=captured_at,
        updated_at=now,
        stage=JobStage.CAPTURED,
        ocr_model=ocr_model,
        llm_model=llm_model,
        screenshot_path=screenshot_path,
        text_path=text_path,
        note_path=note_path,
    )


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        return str(exc)[:500]
    if isinstance(exc, ProviderError):
        return str(exc)[:500]
    return type(exc).__name__
