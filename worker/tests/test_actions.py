from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from capturenote_worker.actions import ScheduleCommandRunner
from capturenote_worker.models import ScheduleCommandConfig


@pytest.mark.asyncio
async def test_schedule_command_passes_message_as_one_argument_and_is_idempotent(
    tmp_path: Path,
) -> None:
    output = tmp_path / "message.json"
    script = tmp_path / "record.py"
    script.write_text(
        "import json, pathlib, sys\n"
        "pathlib.Path(sys.argv[1]).write_text(json.dumps(sys.argv[2]), encoding='utf-8')\n",
        encoding="utf-8",
    )
    template = json.dumps([sys.executable, str(script), str(output), "{{message}}"])
    runner = ScheduleCommandRunner(tmp_path / "receipts")
    message = 'meeting & whoami; $(echo unsafe) "quoted"'
    config = ScheduleCommandConfig(enabled=True, command_template=template)

    first = await runner.run("a1b2c3", message, config)
    output.write_text("unchanged", encoding="utf-8")
    second = await runner.run("a1b2c3", "LLM produced a different retry message", config)

    assert first.succeeded is True
    assert second.succeeded is True
    assert output.read_text(encoding="utf-8") == "unchanged"


@pytest.mark.asyncio
async def test_schedule_command_invalid_template_is_non_fatal(tmp_path: Path) -> None:
    runner = ScheduleCommandRunner(tmp_path / "receipts")
    config = ScheduleCommandConfig.model_construct(
        enabled=True,
        command_template="not-json",
        timeout_seconds=1,
    )

    result = await runner.run("a1b2c3", "task", config)

    assert result.status == "failed"
    assert result.error == "command_template_invalid"


@pytest.mark.asyncio
async def test_schedule_command_rejects_unknown_template_variables(tmp_path: Path) -> None:
    runner = ScheduleCommandRunner(tmp_path / "receipts")
    config = ScheduleCommandConfig.model_construct(
        enabled=True,
        command_template='["tool", "{{message}}", "{{time}}"]',
        timeout_seconds=1,
    )

    result = await runner.run("a1b2c3", "task", config)

    assert result.error == "command_template_invalid"


@pytest.mark.asyncio
async def test_graph_schedule_is_delegated_to_windows_host(tmp_path: Path) -> None:
    runner = ScheduleCommandRunner(tmp_path / "receipts")
    config = ScheduleCommandConfig(enabled=True, mode="Graph")

    result = await runner.run("a1b2c3", "Meet at 15:00", config)

    assert result.status == "host_required"
    assert result.succeeded is None
