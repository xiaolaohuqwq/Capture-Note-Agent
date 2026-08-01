from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
import re
import struct
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from urllib.parse import urlparse

from .actions import ScheduleCommandRunner
from .http import ProviderError
from .llm import OpenAiCompatibleClient
from .logging import SafeLogger
from .models import (
    AgentDecision,
    CaptureRequest,
    CaptureResult,
    ForegroundWindowContext,
    JobStage,
    LlmRuntimeConfig,
    NormalizedBounds,
    OcrDocument,
    OcrMode,
    OcrRuntimeConfig,
    PendingJob,
    SceneType,
)
from .notes import NoteTemplateRenderer, NoteWriter
from .ocr import PaddleOcrVl16Client, PpOcrV6Client
from .reliability import ManifestStore

EventSink = Callable[[str, dict[str, object]], Awaitable[None]]

_EXPLICIT_SCHEDULE_SIGNAL = re.compile(
    r"(?:"
    r"今天|明天|后天|今晚|明早|明晚|本周[一二三四五六日天]?|"
    r"下周[一二三四五六日天]?|星期[一二三四五六日天]|周[一二三四五六日天]|"
    r"\d{1,2}\s*[月/-]\s*\d{1,2}\s*(?:日|号)?|"
    r"\d{1,2}\s*(?::|：)\s*\d{2}|\d{1,2}\s*点(?:半|\d{1,2}分)?|"
    r"截止(?:到|于|时间)?|到期|预约|会议时间|开会|"
    r"\btoday\b|\btomorrow\b|\btonight\b|"
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|"
    r"\bdeadline\b|\bdue\b|\bappointment\b|\bmeeting\s+at\b|"
    r"\b\d{1,2}:\d{2}\b"
    r")",
    re.IGNORECASE,
)

_CHAT_PROCESSES = frozenset(
    {
        "qq",
        "wechat",
        "weixin",
        "telegram",
        "discord",
        "slack",
        "teams",
        "msteams",
        "feishu",
        "lark",
        "dingtalk",
        "whatsapp",
        "signal",
    }
)
_BROWSER_PROCESSES = frozenset(
    {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "iexplore"}
)
_ASSET_BOX = re.compile(r"_(\d+)_(\d+)_(\d+)_(\d+)(?:\.[A-Za-z0-9]+)?$")


class CaptureJobCoordinator:
    _lock = asyncio.Lock()

    def __init__(self, manifests: ManifestStore | None = None) -> None:
        self.manifests = manifests or ManifestStore()
        self.writer = NoteWriter(self.manifests.root.parent / "completed-note-writes")
        self.schedule_actions = ScheduleCommandRunner(
            self.manifests.root.parent / "completed-schedule-actions"
        )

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
            await asyncio.to_thread(self.schedule_actions.forget, job.job_id)
            return CaptureResult(
                job_id=job.job_id,
                summary="",
                screenshot_path=job.screenshot_path,
                context_screenshot_path=job.context_screenshot_path,
                text_path=job.text_path,
                note_path=job.note_path,
            )

        if not job.screenshot_path.exists():
            raise FileNotFoundError(f"saved screenshot is missing: {job.screenshot_path}")
        if job.stage == JobStage.CAPTURED:
            job = self.manifests.transition(job, JobStage.IMAGE_SAVED)
        await emit("progress", {"stage": JobStage.IMAGE_SAVED.value})

        context_text_path = job.context_text_path
        durable_text_exists = _ocr_artifacts_are_durable(job) and job.stage in {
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
            if context_text_path is not None and context_text_path.exists():
                context_plain_text = await asyncio.to_thread(
                    context_text_path.read_text, encoding="utf-8"
                )
                context_document = OcrDocument(
                    plain_text=context_plain_text.rstrip(),
                    blocks=[],
                    model="PaddleOCR-VL-1.6",
                )
            else:
                context_document = document
            asset_paths = await asyncio.to_thread(
                _load_context_asset_paths, job.note_path.parent, job.job_id
            )
            if job.stage == JobStage.OCR_COMPLETED:
                job = self.manifests.transition(job, JobStage.TEXT_SAVED)
            await emit("progress", {"stage": JobStage.TEXT_SAVED.value})
        else:
            ocr_client = create_ocr_client(request.ocr)
            try:
                document = await ocr_client.recognize(job.screenshot_path)
            finally:
                await ocr_client.aclose()
            if not document.plain_text.strip():
                raise ValueError("OCR provider returned an empty successful result")

            context_document = document
            if (
                request.context_ocr is not None
                and job.context_screenshot_path is not None
                and job.context_screenshot_path.exists()
            ):
                context_client = create_ocr_client(request.context_ocr)
                try:
                    context_document = await context_client.recognize(job.context_screenshot_path)
                finally:
                    await context_client.aclose()
            job = self.manifests.transition(job, JobStage.OCR_COMPLETED)
            await emit("progress", {"stage": JobStage.OCR_COMPLETED.value})

            await _atomic_text_write(job.text_path, document.plain_text)
            if context_text_path is not None:
                await _atomic_text_write(context_text_path, context_document.plain_text)
            asset_paths = await asyncio.to_thread(
                _save_context_assets,
                job.note_path.parent,
                job.job_id,
                context_document,
            )
            job = self.manifests.transition(job, JobStage.TEXT_SAVED)
            await emit("progress", {"stage": JobStage.TEXT_SAVED.value})

        if len(document.plain_text) > request.max_ocr_characters_for_llm:
            raise ValueError("OCR text exceeds the configured LLM character limit")
        remaining_context = max(0, request.max_ocr_characters_for_llm - len(document.plain_text))
        context_for_llm = context_document.plain_text[:remaining_context]
        llm = create_llm_client(request.llm)
        try:
            decision = await llm.analyze_capture(
                document.plain_text,
                context_for_llm,
                sorted(asset_paths),
                job.selection_bounds,
                job.foreground_window,
                request.prompt,
            )
        finally:
            await llm.aclose()
        scene_type = _effective_scene_type(
            decision.scene_type,
            job.selection_bounds,
            job.foreground_window,
        )
        decision = decision.model_copy(update={"scene_type": scene_type})
        summary = decision.summary
        job = self.manifests.transition(job, JobStage.LLM_COMPLETED)
        await emit("progress", {"stage": JobStage.LLM_COMPLETED.value})

        schedule_message = _effective_schedule_message(decision, document.plain_text)
        schedule_result = await self.schedule_actions.run(
            job.job_id,
            schedule_message,
            request.schedule,
        )

        source_url = ""
        source_asset_file = ""
        if decision.scene_type == SceneType.WEB:
            source_url = (
                decision.url
                if _is_http_url(decision.url)
                else first_standalone_http_url(context_document.plain_text)
            )
        elif decision.scene_type == SceneType.CHAT:
            source_asset_file = select_chat_avatar_path(
                decision.speaker_avatar_asset,
                asset_paths,
                job.selection_bounds,
                job.context_screenshot_path,
            )
        screenshot_fullfile = _relative_file(
            job.context_screenshot_path,
            job.note_path.parent,
        )
        favicon = _favicon_markdown(decision.scene_type, source_asset_file, source_url)

        rendered = NoteTemplateRenderer.render(
            request.note_template,
            {
                "summary": summary,
                "screenshot_file": job.screenshot_path.relative_to(job.note_path.parent).as_posix(),
                "screenshot_fullfile": screenshot_fullfile,
                "text_file": job.text_path.relative_to(job.note_path.parent).as_posix(),
                "captured_at": job.captured_at.astimezone().strftime("%H:%M"),
                "favicon": favicon,
            },
        )
        await self.writer.append(job.note_path, job.job_id, rendered)
        self.manifests.transition(job, JobStage.NOTE_APPENDED)
        self.manifests.discard(job.job_id)
        await self.writer.forget(job.job_id)
        await asyncio.to_thread(self.schedule_actions.forget, job.job_id)
        await emit("progress", {"stage": JobStage.NOTE_APPENDED.value})
        return CaptureResult(
            job_id=job.job_id,
            summary=summary,
            scene_type=decision.scene_type,
            schedule_message=schedule_message,
            schedule_action_succeeded=schedule_result.succeeded,
            schedule_action_error=schedule_result.error,
            screenshot_path=job.screenshot_path,
            context_screenshot_path=job.context_screenshot_path,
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
        os.replace(temporary, path)

    await asyncio.to_thread(write)


def _save_context_assets(
    root: Path,
    job_id: str,
    document: OcrDocument,
) -> dict[str, str]:
    asset_root = root / "images" / "context"
    asset_root.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for index, asset in enumerate(document.assets):
        if asset.data_base64 is None:
            continue
        try:
            content = base64.b64decode(asset.data_base64, validate=True)
        except (ValueError, binascii.Error):
            continue
        if not content or len(content) > 10 * 1024 * 1024:
            continue
        extension = {
            "image/jpeg": ".jpg",
            "image/webp": ".webp",
        }.get(asset.media_type.lower(), ".png")
        target = asset_root / f"{job_id}-{index + 1:02d}{extension}"
        if not target.exists():
            temporary = target.with_suffix(f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
            with temporary.open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        paths[asset.name] = target.relative_to(root).as_posix()
    _write_asset_map(asset_root / f"{job_id}.json", paths)
    return paths


def _write_asset_map(path: Path, paths: dict[str, str]) -> None:
    temporary = path.with_suffix(f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(paths, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _load_context_asset_paths(root: Path, job_id: str) -> dict[str, str]:
    path = root / "images" / "context" / f"{job_id}.json"
    if not path.exists():
        return {}
    try:
        value: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(value, dict):
        return {}
    mapping = cast(dict[object, object], value)
    return {
        key: item for key, item in mapping.items() if isinstance(key, str) and isinstance(item, str)
    }


def _ocr_artifacts_are_durable(job: PendingJob) -> bool:
    if not job.text_path.exists():
        return False
    if job.context_screenshot_path is None:
        return True
    if job.context_text_path is None or not job.context_text_path.exists():
        return False
    asset_map = job.note_path.parent / "images" / "context" / f"{job.job_id}.json"
    return asset_map.exists()


def _selected_asset_path(name: str, paths: dict[str, str]) -> str:
    return paths.get(name, "")


def select_chat_avatar_path(
    selected_name: str,
    paths: dict[str, str],
    selection: NormalizedBounds | None,
    context_screenshot_path: Path | None,
) -> str:
    dimensions = _png_dimensions(context_screenshot_path)
    if selection is None or dimensions is None:
        return _selected_asset_path(selected_name, paths)
    image_width, image_height = dimensions
    selection_left = selection.left * image_width
    selection_top = selection.top * image_height
    selection_bottom = (selection.top + selection.height) * image_height
    candidates: list[tuple[float, str]] = []
    for name, path in paths.items():
        box = _asset_box(name)
        if box is None:
            continue
        left, top, right, bottom = box
        width = right - left
        height = bottom - top
        if not 20 <= width <= 192 or not 20 <= height <= 192:
            continue
        if not 0.7 <= width / height <= 1.3:
            continue
        center_y = (top + bottom) / 2
        if (
            not selection_top - image_height * 0.03
            <= center_y
            <= (selection_bottom + image_height * 0.03)
        ):
            continue
        if (
            not selection_left - image_width * 0.12
            <= right
            <= (selection_left + image_width * 0.05)
        ):
            continue
        center_x = (left + right) / 2
        distance = ((center_x - selection_left) ** 2 + (center_y - selection_top) ** 2) ** 0.5
        candidates.append((distance, path))
    if candidates:
        return min(candidates)[1]
    return _selected_asset_path(selected_name, paths)


def _asset_box(name: str) -> tuple[int, int, int, int] | None:
    match = _ASSET_BOX.search(name)
    if match is None:
        return None
    left, top, right, bottom = (int(value) for value in match.groups())
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def _png_dimensions(path: Path | None) -> tuple[int, int] | None:
    if path is None:
        return None
    try:
        header = path.read_bytes()[:24]
    except OSError:
        return None
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    width, height = struct.unpack(">II", header[16:24])
    return (width, height) if width > 0 and height > 0 else None


def _relative_file(path: Path | None, root: Path) -> str:
    if path is None or not path.exists():
        return ""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return ""


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def first_standalone_http_url(text: str) -> str:
    for line in text.splitlines():
        candidate = line.strip().rstrip(".,;:!?，。；：！？、")
        if (
            candidate
            and not any(character.isspace() for character in candidate)
            and _is_http_url(candidate)
        ):
            return candidate
    return ""


def _favicon_markdown(scene_type: SceneType, path: str, source_url: str) -> str:
    if scene_type == SceneType.WEB:
        return f"[url]({source_url})" if source_url else ""
    if scene_type == SceneType.CHAT and path:
        return f"![]({path})"
    return ""


def _effective_scene_type(
    model_scene: SceneType,
    selection: NormalizedBounds | None,
    foreground: ForegroundWindowContext | None,
) -> SceneType:
    if selection is None or foreground is None:
        return model_scene
    if _overlap_ratio(selection, foreground.bounds) < 0.5:
        return model_scene
    process = foreground.process_name.lower().removesuffix(".exe")
    if process in _CHAT_PROCESSES:
        return SceneType.CHAT
    if process in _BROWSER_PROCESSES:
        return SceneType.WEB
    return model_scene


def _overlap_ratio(first: NormalizedBounds, second: NormalizedBounds) -> float:
    left = max(first.left, second.left)
    top = max(first.top, second.top)
    right = min(first.left + first.width, second.left + second.width)
    bottom = min(first.top + first.height, second.top + second.height)
    if right <= left or bottom <= top:
        return 0
    return (right - left) * (bottom - top) / (first.width * first.height)


def _effective_schedule_message(decision: AgentDecision, selected_text: str) -> str:
    message = decision.schedule_message.strip()
    if not message:
        return ""
    if decision.scene_type == SceneType.CHAT:
        return message
    if _EXPLICIT_SCHEDULE_SIGNAL.search(selected_text):
        return message
    return ""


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
    context_screenshot_path: Path | None = None,
    text_path: Path,
    context_text_path: Path | None = None,
    note_path: Path,
    selection_bounds: NormalizedBounds | None = None,
    foreground_window: ForegroundWindowContext | None = None,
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
        context_screenshot_path=context_screenshot_path,
        text_path=text_path,
        context_text_path=context_text_path,
        note_path=note_path,
        selection_bounds=selection_bounds,
        foreground_window=foreground_window,
    )


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        return str(exc)[:500]
    if isinstance(exc, ProviderError):
        return str(exc)[:500]
    return type(exc).__name__
