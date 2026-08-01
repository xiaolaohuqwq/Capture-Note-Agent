from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from capturenote_worker.notes import (
    ArtifactPathPolicy,
    NoteTemplateRenderer,
    NoteTemplateValidator,
    NoteWriter,
)


def test_paths_use_capture_date_and_forward_slashes(tmp_path: Path) -> None:
    policy = ArtifactPathPolicy(lambda: "a1b2c3")
    captured = datetime.fromisoformat("2026-07-30T23:59:59+08:00")

    result = policy.prepare(tmp_path / "中文 notes", captured)

    assert result.note_path.name == "2026-07-30.md"
    assert result.screenshot_path.name == "2026-07-30_23-59-59_a1b2c3.png"
    assert result.screenshot_file == "images/2026-07-30_23-59-59_a1b2c3.png"
    assert result.context_screenshot_file == ("images/2026-07-30_23-59-59_a1b2c3_screen.png")
    assert result.text_file == "texts/2026-07-30_23-59-59_a1b2c3.txt"
    assert result.context_text_file == "texts/2026-07-30_23-59-59_a1b2c3_screen.md"
    assert result.context_assets_directory == tmp_path / "\u4e2d\u6587 notes" / "images" / "context"


def test_collision_gets_new_job_id(tmp_path: Path) -> None:
    ids = iter(("aaaaaa", "bbbbbb"))
    policy = ArtifactPathPolicy(lambda: next(ids))
    captured = datetime(2026, 7, 30, 1, 2, 3)
    first = policy.prepare(tmp_path, captured)
    first.screenshot_path.write_bytes(b"existing")

    second = policy.prepare(tmp_path, captured)

    assert second.job_id == "bbbbbb"


def test_template_is_strict_literal_and_has_one_final_newline() -> None:
    template = "{{summary}} / {{text_file}}\n\n"
    rendered = NoteTemplateRenderer.render(
        template,
        {"summary": "literal {{text_file}}", "text_file": "texts/note.txt"},
    )

    assert rendered == "literal {{text_file}} / texts/note.txt\n"
    with pytest.raises(ValueError, match="unknown"):
        NoteTemplateValidator.validate("{{does_not_exist}}")
    with pytest.raises(ValueError, match="malformed"):
        NoteTemplateValidator.validate("{{summary-not-valid}}")


@pytest.mark.asyncio
async def test_note_append_separator_and_duplicate_completion_record(tmp_path: Path) -> None:
    writer = NoteWriter(tmp_path / "completed")
    note = tmp_path / "daily.md"

    assert await writer.append(note, "a1b2c3", "first\n")
    assert not await writer.append(note, "a1b2c3", "duplicate\n")
    assert await writer.append(note, "d4e5f6", "second\n")

    content = note.read_text(encoding="utf-8")
    assert content == "first\n\nsecond\n"
    assert "capturenote:" not in content
    assert len(list(writer.completion_root.glob("*.json"))) == 2
