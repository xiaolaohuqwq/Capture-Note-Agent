from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from capturenote_worker.ocr import (
    PaddleOcrVl16Client,
    PpOcrV6Client,
    normalize_pp_ocr_v6,
    normalize_vl16,
)


def test_pp_ocr_normalizes_reading_order_and_metadata() -> None:
    fixture = {
        "requestId": "req-sanitized",
        "result": {
            "ocrResults": [
                {
                    "prunedResult": {
                        "rec_texts": ["right", "top", "left"],
                        "rec_scores": [0.8, 0.9, 0.7],
                        "rec_boxes": [[100, 50, 150, 70], [10, 10, 50, 30], [5, 50, 50, 70]],
                    }
                }
            ]
        },
    }

    document = normalize_pp_ocr_v6(fixture)

    assert document.plain_text == "top\nleft\nright"
    assert document.request_id == "req-sanitized"
    assert document.blocks[0].confidence == 0.9


def test_vl_preserves_meaningful_blank_lines_and_trims_trailing_space() -> None:
    fixture = {"result": {"layoutParsingResults": [{"markdown": {"text": "Title  \n\nBody  "}}]}}

    document = normalize_vl16(fixture)

    assert document.plain_text == "Title\n\nBody"


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("client_type", "endpoint", "response"),
    [
        (
            PpOcrV6Client,
            "/ocr",
            {"result": {"rec_texts": ["sample"], "rec_scores": [0.9]}},
        ),
        (
            PaddleOcrVl16Client,
            "/layout-parsing",
            {"result": {"markdown": {"text": "sample"}}},
        ),
    ],
)
async def test_official_self_hosted_request_shape_has_no_unverified_fields(
    tmp_path: Path,
    client_type: type[PpOcrV6Client] | type[PaddleOcrVl16Client],
    endpoint: str,
    response: dict[str, object],
) -> None:
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    route = respx.post("https://ocr.test" + endpoint).mock(
        return_value=httpx.Response(200, json=response)
    )
    client = client_type(
        base_url="https://ocr.test",
        endpoint=endpoint,
        api_key="secret-token",
        auth_scheme="Bearer",
    )
    try:
        document = await client.recognize(png)
    finally:
        await client.aclose()

    request = route.calls.last.request
    payload = json.loads(request.content)
    assert set(payload) == {"file", "fileType"}
    assert payload["fileType"] == 1
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert document.plain_text == "sample"
