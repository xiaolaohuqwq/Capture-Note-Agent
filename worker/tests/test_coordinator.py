from __future__ import annotations

import asyncio
import base64
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import capturenote_worker.coordinator as coordinator_module
from capturenote_worker.coordinator import CaptureJobCoordinator, new_pending_job
from capturenote_worker.models import (
    AgentDecision,
    CaptureRequest,
    ForegroundWindowContext,
    JobStage,
    LlmRuntimeConfig,
    NormalizedBounds,
    OcrAsset,
    OcrBlock,
    OcrDocument,
    OcrRuntimeConfig,
    SceneType,
    ScheduleCommandConfig,
)
from capturenote_worker.notes import DEFAULT_TEMPLATE
from capturenote_worker.reliability import ManifestStore


class FakeOcr:
    def __init__(self, *, fail: bool = False, document: OcrDocument | None = None) -> None:
        self.calls = 0
        self.fail = fail
        self.document = document
        self.paths: list[Path] = []

    async def recognize(self, png_path: Path) -> OcrDocument:
        self.calls += 1
        self.paths.append(png_path)
        if self.fail:
            raise RuntimeError("OCR failed")
        return self.document or OcrDocument(
            plain_text="durable OCR text",
            blocks=[OcrBlock(text="durable OCR text")],
            model="PP-OCRv6",
        )

    async def aclose(self) -> None:
        return None


class FakeLlm:
    def __init__(
        self,
        *,
        fail: bool = False,
        decision: AgentDecision | None = None,
    ) -> None:
        self.calls = 0
        self.fail = fail
        self.decision = decision or AgentDecision(summary="summary")

    async def summarize(self, ocr_text: str, prompt: str) -> str:
        self.calls += 1
        if self.fail:
            raise RuntimeError("LLM failed")
        return "summary"

    async def analyze_capture(
        self,
        selected_text: str,
        context_text: str,
        asset_names: list[str],
        selection_bounds: NormalizedBounds | None,
        foreground_window: ForegroundWindowContext | None,
        prompt: str,
    ) -> AgentDecision:
        self.calls += 1
        if self.fail:
            raise RuntimeError("LLM failed")
        return self.decision

    async def aclose(self) -> None:
        return None


class BlockingOcr(FakeOcr):
    async def recognize(self, png_path: Path) -> OcrDocument:
        self.calls += 1
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class BlockingLlm(FakeLlm):
    async def summarize(self, ocr_text: str, prompt: str) -> str:
        self.calls += 1
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async def analyze_capture(
        self,
        selected_text: str,
        context_text: str,
        asset_names: list[str],
        selection_bounds: NormalizedBounds | None,
        foreground_window: ForegroundWindowContext | None,
        prompt: str,
    ) -> AgentDecision:
        self.calls += 1
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class EmptyOcr(FakeOcr):
    async def recognize(self, png_path: Path) -> OcrDocument:
        self.calls += 1
        return OcrDocument(plain_text="   ", blocks=[], model="PP-OCRv6")


def ocr_factory(client: FakeOcr) -> Callable[[OcrRuntimeConfig], FakeOcr]:
    def create(_config: OcrRuntimeConfig) -> FakeOcr:
        return client

    return create


def llm_factory(client: FakeLlm) -> Callable[[LlmRuntimeConfig], FakeLlm]:
    def create(_config: LlmRuntimeConfig) -> FakeLlm:
        return client

    return create


def test_chat_avatar_falls_back_to_small_asset_near_selection(tmp_path: Path) -> None:
    context = tmp_path / "screen.png"
    context.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\x0dIHDR"
        + (1920).to_bytes(4, "big")
        + (1080).to_bytes(4, "big")
    )
    paths = {
        "imgs/img_in_header_image_box_490_10_515_30.jpg": "images/context/header.jpg",
        "imgs/img_in_image_box_488_178_1529_995.jpg": "images/context/window.jpg",
        "imgs/img_in_image_box_747_506_784_543.jpg": "images/context/avatar-1.jpg",
        "imgs/img_in_image_box_746_590_784_627.jpg": "images/context/avatar-2.jpg",
    }
    selection = NormalizedBounds(left=0.408, top=0.32, width=0.3, height=0.34)

    result = coordinator_module.select_chat_avatar_path("", paths, selection, context)

    assert result == "images/context/avatar-1.jpg"
    assert (
        coordinator_module.select_chat_avatar_path(
            "imgs/img_in_image_box_746_590_784_627.jpg", paths, selection, context
        )
        == "images/context/avatar-1.jpg"
    )


def forbidden_ocr_factory(_config: OcrRuntimeConfig) -> FakeOcr:
    pytest.fail("OCR must not run")


def make_request(job_id: str) -> CaptureRequest:
    return CaptureRequest(
        job_id=job_id,
        ocr=OcrRuntimeConfig.model_validate({"base_url": "https://ocr.test", "endpoint": "/ocr"}),
        llm=LlmRuntimeConfig.model_validate({"base_url": "https://llm.test", "model": "model"}),
        prompt="prompt",
        note_template=DEFAULT_TEMPLATE,
    )


def create_job(tmp_path: Path, manifests: ManifestStore) -> str:
    job_id = "a1b2c3"
    screenshot = tmp_path / "images" / "capture.png"
    screenshot.parent.mkdir(parents=True)
    screenshot.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    job = new_pending_job(
        job_id=job_id,
        captured_at=datetime(2026, 7, 30, 12, 34, tzinfo=UTC),
        ocr_model="PP-OCRv6",
        llm_model="model",
        screenshot_path=screenshot,
        text_path=tmp_path / "texts" / "capture.txt",
        note_path=tmp_path / "2026-07-30.md",
    )
    manifests.save(job)
    return job_id


@pytest.mark.asyncio
async def test_happy_path_orders_stages_and_deletes_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    ocr = FakeOcr()
    llm = FakeLlm()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))
    events: list[str] = []

    async def emit(_kind: str, payload: dict[str, object]) -> None:
        events.append(str(payload["stage"]))

    result = await CaptureJobCoordinator(manifests).run(make_request(job_id), emit)

    assert result.summary == "summary"
    assert events == ["ImageSaved", "OcrCompleted", "TextSaved", "LlmCompleted", "NoteAppended"]
    assert not manifests.path_for(job_id).exists()
    assert (tmp_path / "texts" / "capture.txt").read_text(encoding="utf-8") == "durable OCR text\n"
    note = (tmp_path / "2026-07-30.md").read_text(encoding="utf-8")
    assert note.splitlines()[0].startswith("> [!NOTE] ")
    assert note.splitlines()[0].endswith(":34")
    assert "capturenote:" not in note
    assert not (tmp_path / "completed-note-writes" / f"{job_id}.json").exists()


@pytest.mark.asyncio
async def test_llm_failure_preserves_png_txt_and_retry_skips_ocr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    first_ocr = FakeOcr()
    failing_llm = FakeLlm(fail=True)
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(first_ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(failing_llm))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    with pytest.raises(RuntimeError, match="LLM"):
        await CaptureJobCoordinator(manifests).run(make_request(job_id), emit)
    assert manifests.load(job_id).stage == JobStage.TEXT_SAVED
    assert manifests.load(job_id).screenshot_path.exists()
    assert manifests.load(job_id).text_path.exists()

    retry_ocr = FakeOcr(fail=True)
    successful_llm = FakeLlm()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(retry_ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(successful_llm))
    await CaptureJobCoordinator(manifests).run(make_request(job_id), emit)

    assert retry_ocr.calls == 0
    assert successful_llm.calls == 1


@pytest.mark.asyncio
async def test_existing_completion_record_prevents_duplicate_append(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    job = manifests.load(job_id)
    coordinator = CaptureJobCoordinator(manifests)
    assert await coordinator.writer.append(job.note_path, job_id, "entry\n")
    monkeypatch.setattr(
        coordinator_module,
        "create_ocr_client",
        forbidden_ocr_factory,
    )

    async def emit(_kind: str, _payload: dict[str, Any]) -> None:
        return None

    await coordinator.run(make_request(job_id), emit)

    assert job.note_path.read_text(encoding="utf-8") == "entry\n"
    assert not manifests.path_for(job_id).exists()
    assert not (tmp_path / "completed-note-writes" / f"{job_id}.json").exists()


@pytest.mark.asyncio
async def test_ocr_failure_preserves_image_and_does_not_call_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    ocr = FakeOcr(fail=True)
    llm = FakeLlm()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    with pytest.raises(RuntimeError, match="OCR"):
        await CaptureJobCoordinator(manifests).run(make_request(job_id), emit)

    job = manifests.load(job_id)
    assert job.stage == JobStage.IMAGE_SAVED
    assert job.screenshot_path.exists()
    assert not job.text_path.exists()
    assert llm.calls == 0


@pytest.mark.asyncio
async def test_cancellation_during_ocr_leaves_image_saved_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    ocr = BlockingOcr()
    llm = FakeLlm()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    task = asyncio.create_task(CaptureJobCoordinator(manifests).run(make_request(job_id), emit))
    while ocr.calls == 0:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert manifests.load(job_id).stage == JobStage.IMAGE_SAVED
    assert manifests.load(job_id).screenshot_path.exists()
    assert llm.calls == 0


@pytest.mark.asyncio
async def test_cancellation_during_llm_preserves_text_saved_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    ocr = FakeOcr()
    llm = BlockingLlm()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    task = asyncio.create_task(CaptureJobCoordinator(manifests).run(make_request(job_id), emit))
    while llm.calls == 0:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert manifests.load(job_id).stage == JobStage.TEXT_SAVED
    assert manifests.load(job_id).text_path.exists()


@pytest.mark.asyncio
async def test_empty_ocr_is_visible_failure_and_never_calls_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    ocr = EmptyOcr()
    llm = FakeLlm()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    with pytest.raises(ValueError, match="empty"):
        await CaptureJobCoordinator(manifests).run(make_request(job_id), emit)

    assert llm.calls == 0
    assert manifests.load(job_id).stage == JobStage.IMAGE_SAVED
    assert not manifests.load(job_id).text_path.exists()


@pytest.mark.asyncio
async def test_retry_from_ocr_completed_uses_durable_text_and_reruns_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    job = manifests.load(job_id)
    job.text_path.parent.mkdir(parents=True)
    job.text_path.write_text("recovered text\n", encoding="utf-8")
    manifests.transition(job, JobStage.OCR_COMPLETED)
    ocr = FakeOcr(fail=True)
    llm = FakeLlm()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    await CaptureJobCoordinator(manifests).run(make_request(job_id), emit)

    assert ocr.calls == 0
    assert llm.calls == 1


@pytest.mark.asyncio
async def test_incomplete_context_artifacts_rerun_both_ocr_clients(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = "a1b2c3"
    screenshot = tmp_path / "images" / "capture.png"
    context_screenshot = tmp_path / "images" / "capture_screen.png"
    screenshot.parent.mkdir(parents=True)
    screenshot.write_bytes(b"\x89PNG\r\n\x1a\nselected")
    context_screenshot.write_bytes(b"\x89PNG\r\n\x1a\ncontext")
    text = tmp_path / "texts" / "capture.txt"
    text.parent.mkdir(parents=True)
    text.write_text("partial selected text\n", encoding="utf-8")
    job = new_pending_job(
        job_id=job_id,
        captured_at=datetime(2026, 7, 30, 12, 34, tzinfo=UTC),
        ocr_model="PP-OCRv6",
        llm_model="model",
        screenshot_path=screenshot,
        context_screenshot_path=context_screenshot,
        text_path=text,
        context_text_path=tmp_path / "texts" / "capture_screen.md",
        note_path=tmp_path / "2026-07-30.md",
    )
    manifests.save(job)
    manifests.transition(job, JobStage.OCR_COMPLETED)

    selected_ocr = FakeOcr()
    context_ocr = FakeOcr(
        document=OcrDocument(
            plain_text="context",
            blocks=[OcrBlock(text="context")],
            model="PaddleOCR-VL-1.6",
        )
    )
    clients = iter((selected_ocr, context_ocr))

    def create_dual_ocr(_config: OcrRuntimeConfig) -> FakeOcr:
        return next(clients)

    monkeypatch.setattr(coordinator_module, "create_ocr_client", create_dual_ocr)
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(FakeLlm()))
    request = make_request(job_id).model_copy(
        update={
            "context_ocr": OcrRuntimeConfig.model_validate(
                {
                    "mode": "PaddleOcrVl16",
                    "base_url": "https://ocr.test",
                    "endpoint": "/layout-parsing",
                }
            )
        }
    )

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    await CaptureJobCoordinator(manifests).run(request, emit)

    assert selected_ocr.calls == 1
    assert context_ocr.calls == 1
    assert text.read_text(encoding="utf-8") == "durable OCR text\n"
    assert (tmp_path / "images" / "context" / f"{job_id}.json").exists()


@pytest.mark.asyncio
async def test_llm_completed_is_not_durable_until_append_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    job = manifests.load(job_id)
    job.text_path.parent.mkdir(parents=True)
    job.text_path.write_text("recovered text\n", encoding="utf-8")
    manifests.transition(job, JobStage.LLM_COMPLETED)
    ocr = FakeOcr(fail=True)
    llm = FakeLlm()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    await CaptureJobCoordinator(manifests).run(make_request(job_id), emit)

    assert ocr.calls == 0
    assert llm.calls == 1


@pytest.mark.asyncio
async def test_second_concurrent_job_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first_manifests = ManifestStore(tmp_path / "jobs-first")
    second_manifests = ManifestStore(tmp_path / "jobs-second")
    first_id = create_job(tmp_path / "first", first_manifests)
    second_id = create_job(tmp_path / "second", second_manifests)
    blocking_ocr = BlockingOcr()
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(blocking_ocr))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    first = asyncio.create_task(
        CaptureJobCoordinator(first_manifests).run(make_request(first_id), emit)
    )
    while blocking_ocr.calls == 0:
        await asyncio.sleep(0)

    with pytest.raises(RuntimeError, match="already processing"):
        await CaptureJobCoordinator(second_manifests).run(make_request(second_id), emit)

    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first


@pytest.mark.asyncio
async def test_dual_ocr_scene_assets_schedule_and_template_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = "a1b2c3"
    screenshot = tmp_path / "images" / "capture.png"
    context_screenshot = tmp_path / "images" / "capture_screen.png"
    screenshot.parent.mkdir(parents=True)
    screenshot.write_bytes(b"\x89PNG\r\n\x1a\nselected")
    context_screenshot.write_bytes(b"\x89PNG\r\n\x1a\ncontext")
    context_text = tmp_path / "texts" / "capture_screen.md"
    job = new_pending_job(
        job_id=job_id,
        captured_at=datetime(2026, 7, 30, 12, 34, tzinfo=UTC),
        ocr_model="PP-OCRv6",
        llm_model="model",
        screenshot_path=screenshot,
        context_screenshot_path=context_screenshot,
        text_path=tmp_path / "texts" / "capture.txt",
        context_text_path=context_text,
        note_path=tmp_path / "2026-07-30.md",
    )
    manifests.save(job)

    selected_ocr = FakeOcr(
        document=OcrDocument(
            plain_text="Meet at 15:00",
            blocks=[OcrBlock(text="Meet at 15:00")],
            model="PP-OCRv6",
        )
    )
    context_ocr = FakeOcr(
        document=OcrDocument(
            plain_text="Team chat\nMeet at 15:00",
            blocks=[OcrBlock(text="Team chat\nMeet at 15:00")],
            model="PaddleOCR-VL-1.6",
            assets=[
                OcrAsset(
                    name="avatar.png",
                    data_base64=base64.b64encode(b"image-bytes").decode("ascii"),
                )
            ],
        )
    )
    ocr_clients = iter((selected_ocr, context_ocr))

    def create_dual_ocr(_config: OcrRuntimeConfig) -> FakeOcr:
        return next(ocr_clients)

    monkeypatch.setattr(coordinator_module, "create_ocr_client", create_dual_ocr)
    llm = FakeLlm(
        decision=AgentDecision(
            summary="meeting note",
            scene_type=SceneType.CHAT,
            speaker_avatar_asset="avatar.png",
            chat_name="Team chat",
            schedule_message="Meet at 15:00",
        )
    )
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))

    recorded = tmp_path / "schedule.json"
    recorder = tmp_path / "record.py"
    recorder.write_text(
        "import json, pathlib, sys\n"
        "pathlib.Path(sys.argv[1]).write_text(json.dumps(sys.argv[2]), encoding='utf-8')\n",
        encoding="utf-8",
    )
    request = make_request(job_id).model_copy(
        update={
            "context_ocr": OcrRuntimeConfig.model_validate(
                {
                    "mode": "PaddleOcrVl16",
                    "base_url": "https://ocr.test",
                    "endpoint": "/layout-parsing",
                }
            ),
            "schedule": ScheduleCommandConfig(
                enabled=True,
                command_template=json.dumps(
                    [sys.executable, str(recorder), str(recorded), "{{message}}"]
                ),
            ),
            "note_template": ("{{summary}}|{{screenshot_fullfile}}|{{favicon}}"),
        }
    )

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    result = await CaptureJobCoordinator(manifests).run(request, emit)

    assert selected_ocr.paths == [screenshot]
    assert context_ocr.paths == [context_screenshot]
    assert result.scene_type == SceneType.CHAT
    assert result.schedule_action_succeeded is True
    assert json.loads(recorded.read_text(encoding="utf-8")) == "Meet at 15:00"
    assert context_text.read_text(encoding="utf-8") == "Team chat\nMeet at 15:00\n"
    context_assets = list((tmp_path / "images" / "context").glob(f"{job_id}-*.png"))
    assert len(context_assets) == 1
    assert context_assets[0].name == f"{job_id}-01.png"
    note = (tmp_path / "2026-07-30.md").read_text(encoding="utf-8")
    assert "meeting note|images/capture_screen.png|![](images/context/" in note
    assert note.endswith(f"{job_id}-01.png)\n")
    assert not (tmp_path / "completed-schedule-actions" / f"{job_id}.json").exists()


@pytest.mark.asyncio
async def test_general_advice_does_not_run_schedule_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    ocr = FakeOcr(
        document=OcrDocument(
            plain_text="学习时要做笔记然后定期复盘，并明确自己的长期目标。",
            blocks=[],
            model="PP-OCRv6",
        )
    )
    llm = FakeLlm(
        decision=AgentDecision(
            summary="学习经验",
            scene_type=SceneType.OTHER,
            schedule_message="定期复盘学习笔记",
        )
    )
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))
    recorded = tmp_path / "schedule.json"
    recorder_code = f"from pathlib import Path; Path({str(recorded)!r}).touch()"
    request = make_request(job_id).model_copy(
        update={
            "schedule": ScheduleCommandConfig(
                enabled=True,
                command_template=json.dumps([sys.executable, "-c", recorder_code, "{{message}}"]),
            ),
            "note_template": "{{summary}}",
        }
    )

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    result = await CaptureJobCoordinator(manifests).run(request, emit)

    assert result.schedule_message == ""
    assert result.schedule_action_succeeded is None
    assert not recorded.exists()
    assert (tmp_path / "2026-07-30.md").read_text(encoding="utf-8") == "学习经验\n"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("decision", "expected"),
    [
        (
            AgentDecision(
                summary="web note",
                scene_type=SceneType.WEB,
                favicon_asset="icon.png",
                chat_name="must not leak",
            ),
            "[url](https://example.test/from-header)",
        ),
        (
            AgentDecision(
                summary="other note",
                scene_type=SceneType.OTHER,
                url="https://must-not-leak.test",
                chat_name="must not leak",
            ),
            "",
        ),
    ],
)
async def test_favicon_markdown_is_limited_by_scene_type(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    decision: AgentDecision,
    expected: str,
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    context_screenshot = tmp_path / "images" / "capture_screen.png"
    context_screenshot.write_bytes(b"\x89PNG\r\n\x1a\ncontext")
    job = manifests.load(job_id).model_copy(
        update={
            "context_screenshot_path": context_screenshot,
            "context_text_path": tmp_path / "texts" / "capture_screen.md",
        }
    )
    manifests.save(job)
    ocr = FakeOcr(
        document=OcrDocument(
            plain_text="page",
            blocks=[],
            model="PP-OCRv6",
            assets=[],
        )
    )
    context_ocr = FakeOcr(
        document=OcrDocument(
            plain_text="https://example.test/from-header\n\ncontext",
            blocks=[],
            model="PaddleOCR-VL-1.6",
            assets=[
                OcrAsset(
                    name="icon.png",
                    data_base64=base64.b64encode(b"icon").decode("ascii"),
                )
            ],
        )
    )
    clients = iter((ocr, context_ocr))
    llm = FakeLlm(decision=decision)

    def create_context_ocr(_config: OcrRuntimeConfig) -> FakeOcr:
        return next(clients)

    monkeypatch.setattr(coordinator_module, "create_ocr_client", create_context_ocr)
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))
    request = make_request(job_id).model_copy(
        update={
            "context_ocr": OcrRuntimeConfig.model_validate(
                {
                    "mode": "PaddleOcrVl16",
                    "base_url": "https://ocr.test",
                    "endpoint": "/layout-parsing",
                }
            ),
            "note_template": "{{favicon}}",
        }
    )

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    await CaptureJobCoordinator(manifests).run(request, emit)

    note = (tmp_path / "2026-07-30.md").read_text(encoding="utf-8")
    assert note == (expected + "\n" if expected else "\n")


@pytest.mark.asyncio
async def test_qq_foreground_window_overrides_background_web_scene(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifests = ManifestStore(tmp_path / "jobs")
    job_id = create_job(tmp_path, manifests)
    selection = NormalizedBounds(left=0.42, top=0.33, width=0.29, height=0.32)
    foreground = ForegroundWindowContext(
        process_name="QQ",
        title="UESTC_XCPC_2025",
        bounds=NormalizedBounds(left=0.28, top=0.02, width=0.54, height=0.90),
    )
    job = manifests.load(job_id).model_copy(
        update={"selection_bounds": selection, "foreground_window": foreground}
    )
    manifests.save(job)
    ocr = FakeOcr()
    llm = FakeLlm(
        decision=AgentDecision(
            summary="chat note",
            scene_type=SceneType.WEB,
            url="https://background.example.test",
        )
    )
    monkeypatch.setattr(coordinator_module, "create_ocr_client", ocr_factory(ocr))
    monkeypatch.setattr(coordinator_module, "create_llm_client", llm_factory(llm))

    async def emit(_kind: str, _payload: dict[str, object]) -> None:
        return None

    result = await CaptureJobCoordinator(manifests).run(make_request(job_id), emit)

    assert result.scene_type == SceneType.CHAT
