from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import capturenote_worker.coordinator as coordinator_module
from capturenote_worker.coordinator import CaptureJobCoordinator, new_pending_job
from capturenote_worker.models import (
    CaptureRequest,
    JobStage,
    LlmRuntimeConfig,
    OcrBlock,
    OcrDocument,
    OcrRuntimeConfig,
)
from capturenote_worker.notes import DEFAULT_TEMPLATE
from capturenote_worker.reliability import ManifestStore


class FakeOcr:
    def __init__(self, *, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    async def recognize(self, png_path: Path) -> OcrDocument:
        self.calls += 1
        if self.fail:
            raise RuntimeError("OCR failed")
        return OcrDocument(
            plain_text="durable OCR text",
            blocks=[OcrBlock(text="durable OCR text")],
            model="PP-OCRv6",
        )

    async def aclose(self) -> None:
        return None


class FakeLlm:
    def __init__(self, *, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    async def summarize(self, ocr_text: str, prompt: str) -> str:
        self.calls += 1
        if self.fail:
            raise RuntimeError("LLM failed")
        return "summary"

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
