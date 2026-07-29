from __future__ import annotations

from pathlib import Path

from capturenote_worker.logging import SafeLogger


def test_safe_logger_hashes_request_and_has_no_payload_parameter(tmp_path: Path) -> None:
    logger = SafeLogger(tmp_path, max_files=2, max_bytes=1000)

    logger.write(
        "ProviderError",
        request_id="private-request-name",
        stage="OCR",
        status=429,
        duration_ms=123,
        retry_count=2,
    )

    content = next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")
    assert "private-request-name" not in content
    assert "ProviderError" in content
    assert '"status":429' in content
