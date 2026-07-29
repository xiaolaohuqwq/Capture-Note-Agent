from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from jsonschema import Draft202012Validator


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
    by_request_id = {event["request_id"]: event for event in events if event["request_id"]}
    assert by_request_id["中文-id"]["payload"] == {"message": "pong"}
    assert by_request_id["old"]["code"] == "unsupported_version"
    assert any(event.get("code") == "invalid_request" for event in events)
    assert "private" not in result.stderr

    event_schema = json.loads(
        (root.parent / "protocol" / "v1" / "event.schema.json").read_text(encoding="utf-8")
    )
    validator = Draft202012Validator(event_schema)
    for event in events:
        validator.validate(event)


def test_checked_in_protocol_examples_validate() -> None:
    repository = Path(__file__).parents[2]
    protocol = repository / "protocol" / "v1"
    request_schema = json.loads((protocol / "request.schema.json").read_text(encoding="utf-8"))
    event_schema = json.loads((protocol / "event.schema.json").read_text(encoding="utf-8"))

    Draft202012Validator(request_schema).validate(
        json.loads((protocol / "examples" / "ping.request.json").read_text(encoding="utf-8"))
    )
    event_validator = Draft202012Validator(event_schema)
    event_validator.validate(
        json.loads((protocol / "examples" / "ready.event.json").read_text(encoding="utf-8"))
    )
    event_validator.validate(
        json.loads((protocol / "examples" / "ping.result.json").read_text(encoding="utf-8"))
    )
