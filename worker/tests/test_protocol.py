from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


def _run_worker(root: Path, data_root: Path, lines: list[str]) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["CAPTURENOTE_TEST_DATA_DIR"] = str(data_root)
    return subprocess.run(
        ["uv", "run", "--project", str(root), "capturenote-worker"],
        input="\n".join(lines) + "\n",
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=True,
        timeout=15,
        env=environment,
    )


def test_ping_utf8_version_and_malformed_requests(tmp_path: Path) -> None:
    root = Path(__file__).parents[1]
    result = _run_worker(
        root,
        tmp_path,
        [
            json.dumps(
                {"version": 1, "request_id": "中文-id", "method": "ping", "payload": {}},
                ensure_ascii=False,
            ),
            "not-json",
            json.dumps({"version": 2, "request_id": "old", "method": "ping", "payload": {}}),
        ],
    )
    events = [json.loads(line) for line in result.stdout.splitlines()]

    assert all(isinstance(event, dict) for event in events)
    assert events[0]["type"] == "ready"
    assert events[1]["request_id"] == "中文-id"
    assert events[1]["payload"] == {"message": "pong"}
    assert events[2]["code"] == "invalid_request"
    assert events[3]["code"] == "unsupported_version"
    assert "private" not in result.stderr
