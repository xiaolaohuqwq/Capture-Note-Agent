from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import httpx
import pytest
import respx

from capturenote_worker.logging import SafeLogger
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


def test_vl_prepends_structured_header_content() -> None:
    fixture = {
        "result": {
            "layoutParsingResults": [
                {
                    "markdown": {"text": "Page body"},
                    "parsing_res_list": [
                        {
                            "block_label": "header",
                            "block_content": (
                                "https://my.feishu.cn/wiki/KNh5wPCxGi1qpYkK4nGcojabnbDb"
                            ),
                        },
                        {"block_label": "text", "block_content": "Page body"},
                    ],
                }
            ]
        }
    }

    document = normalize_vl16(fixture)

    assert document.plain_text == (
        "https://my.feishu.cn/wiki/KNh5wPCxGi1qpYkK4nGcojabnbDb\n\nPage body"
    )


def test_vl_extracts_markdown_image_assets() -> None:
    fixture = {
        "result": {
            "layoutParsingResults": [
                {
                    "markdown": {
                        "text": "# Chat\n\n![](avatar.png)",
                        "images": {
                            "avatar.png": {
                                "base64": "aGVsbG8gaGVsbG8gaGVsbG8gaGVsbG8=",
                                "mime_type": "image/png",
                                "bbox": [10, 20, 30, 40],
                            }
                        },
                    }
                }
            ]
        }
    }

    document = normalize_vl16(fixture)

    assert len(document.assets) == 1
    assert document.assets[0].name == "avatar.png"
    assert document.assets[0].data_base64 == "aGVsbG8gaGVsbG8gaGVsbG8gaGVsbG8="
    assert document.assets[0].bounds == (10, 20, 30, 40)


def test_vl_extracts_official_output_images() -> None:
    fixture: dict[str, object] = {
        "result": {
            "layoutParsingResults": [
                {
                    "markdown": {"text": "Page", "images": {}},
                    "outputImages": {
                        "layout_visualization.jpg": "aGVsbG8gaGVsbG8gaGVsbG8gaGVsbG8="
                    },
                }
            ]
        }
    }

    document = normalize_vl16(fixture)

    assert [asset.name for asset in document.assets] == ["layout_visualization.jpg"]
    assert document.assets[0].media_type == "image/jpeg"


@pytest.mark.asyncio
@respx.mock
async def test_vl_keeps_text_when_optional_asset_is_not_an_image(tmp_path: Path) -> None:
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    respx.post("https://ocr.test/layout-parsing").mock(
        return_value=httpx.Response(
            200,
            json={
                "requestId": "sanitized-request",
                "result": {
                    "markdown": {"text": "recognized text"},
                    "outputImages": {"avatar.png": "https://assets.test/avatar.png"},
                },
            },
        )
    )
    respx.get("https://assets.test/avatar.png").mock(
        return_value=httpx.Response(
            200,
            text="asset unavailable",
            headers={"Content-Type": "text/plain"},
        )
    )
    log_root = tmp_path / "logs"
    client = PaddleOcrVl16Client(
        base_url="https://ocr.test",
        endpoint="/layout-parsing",
        api_key="secret-token",
        logger=SafeLogger(log_root),
    )
    try:
        document = await client.recognize(png)
    finally:
        await client.aclose()

    assert document.plain_text == "recognized text"
    assert document.assets == []
    assert '"category":"ocr_asset_skipped"' in next(log_root.glob("*.jsonl")).read_text(
        encoding="utf-8"
    )


@pytest.mark.asyncio
@respx.mock
async def test_vl_accepts_image_bytes_with_generic_content_type(tmp_path: Path) -> None:
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    respx.post("https://ocr.test/layout-parsing").mock(
        return_value=httpx.Response(
            200,
            json={
                "result": {
                    "markdown": {"text": "recognized text"},
                    "outputImages": {"layout": "https://assets.test/layout"},
                }
            },
        )
    )
    image = b"\xff\xd8\xff\xe0" + b"image-bytes"
    respx.get("https://assets.test/layout").mock(
        return_value=httpx.Response(
            200,
            content=image,
            headers={"Content-Type": "application/octet-stream"},
        )
    )
    client = PaddleOcrVl16Client(
        base_url="https://ocr.test",
        endpoint="/layout-parsing",
        api_key="secret-token",
    )
    try:
        document = await client.recognize(png)
    finally:
        await client.aclose()

    assert document.plain_text == "recognized text"
    assert len(document.assets) == 1
    assert document.assets[0].media_type == "image/jpeg"
    assert base64.b64decode(document.assets[0].data_base64 or "") == image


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


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("client_type", "model", "optional_field", "jsonl", "expected_text"),
    [
        (
            PpOcrV6Client,
            "PP-OCRv6",
            "useTextlineOrientation",
            (
                '{"result":{"ocrResults":[{"prunedResult":'
                '{"rec_texts":["hosted text"],"rec_scores":[0.9]}}]}}\n'
            ),
            "hosted text",
        ),
        (
            PaddleOcrVl16Client,
            "PaddleOCR-VL-1.6",
            "useChartRecognition",
            (
                '{"result":{"layoutParsingResults":[{"markdown":'
                '{"text":"# Title\\n\\nBody","images":{}},"outputImages":{}}]}}\n'
            ),
            "# Title\n\nBody",
        ),
    ],
)
async def test_aistudio_job_submission_polling_and_jsonl_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    client_type: type[PpOcrV6Client] | type[PaddleOcrVl16Client],
    model: str,
    optional_field: str,
    jsonl: str,
    expected_text: str,
) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("capturenote_worker.ocr.clients.asyncio.sleep", no_sleep)
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nharmless")
    submit = respx.post("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs").mock(
        return_value=httpx.Response(200, json={"data": {"jobId": "sanitized-job"}})
    )
    poll = respx.get("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs/sanitized-job").mock(
        side_effect=[
            httpx.Response(200, json={"data": {"state": "pending"}}),
            httpx.Response(
                200,
                json={
                    "data": {
                        "state": "done",
                        "resultUrl": {"jsonUrl": "https://result.test/result.jsonl"},
                    }
                },
            ),
        ]
    )
    result_route = respx.get("https://result.test/result.jsonl").mock(
        return_value=httpx.Response(200, text=jsonl)
    )
    client = client_type(
        base_url="https://paddleocr.aistudio-app.com",
        endpoint="/api/v2/ocr/jobs",
        api_key="secret-token",
        auth_scheme="Bearer",
    )
    try:
        document = await client.recognize(png)
    finally:
        await client.aclose()

    request = submit.calls.last.request
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert request.headers["Content-Type"].startswith("multipart/form-data;")
    assert b'name="file"' in request.content
    assert b'name="model"' in request.content
    assert model.encode() in request.content
    assert b'name="optionalPayload"' in request.content
    assert optional_field.encode() in request.content
    assert len(poll.calls) == 2
    assert len(result_route.calls) == 1
    assert document.plain_text == expected_text
    assert document.request_id == "sanitized-job"


@pytest.mark.asyncio
@respx.mock
async def test_aistudio_failed_job_is_redacted(tmp_path: Path) -> None:
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nharmless")
    respx.post("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs").mock(
        return_value=httpx.Response(200, json={"data": {"jobId": "sanitized-job"}})
    )
    respx.get("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs/sanitized-job").mock(
        return_value=httpx.Response(
            200,
            json={"data": {"state": "failed", "errorMsg": "private provider detail"}},
        )
    )
    client = PpOcrV6Client(
        base_url="https://paddleocr.aistudio-app.com",
        endpoint="/api/v2/ocr/jobs",
        api_key="secret-token",
    )
    try:
        with pytest.raises(Exception, match="failed") as error:
            await client.recognize(png)
    finally:
        await client.aclose()

    assert "private provider detail" not in str(error.value)
    assert "secret-token" not in str(error.value)


@pytest.mark.asyncio
@respx.mock
async def test_aistudio_polling_can_be_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nharmless")
    respx.post("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs").mock(
        return_value=httpx.Response(200, json={"data": {"jobId": "sanitized-job"}})
    )
    respx.get("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs/sanitized-job").mock(
        return_value=httpx.Response(200, json={"data": {"state": "pending"}})
    )
    sleeping = asyncio.Event()

    async def block_sleep(_seconds: float) -> None:
        sleeping.set()
        await asyncio.Event().wait()

    monkeypatch.setattr("capturenote_worker.ocr.clients.asyncio.sleep", block_sleep)
    client = PpOcrV6Client(
        base_url="https://paddleocr.aistudio-app.com",
        endpoint="/api/v2/ocr/jobs",
        api_key="secret-token",
    )
    task = asyncio.create_task(client.recognize(png))
    await asyncio.wait_for(sleeping.wait(), timeout=2)
    task.cancel()
    try:
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        await client.aclose()


@pytest.mark.asyncio
@respx.mock
async def test_aistudio_combines_multiple_jsonl_documents(tmp_path: Path) -> None:
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nharmless")
    respx.post("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs").mock(
        return_value=httpx.Response(200, json={"data": {"jobId": "sanitized-job"}})
    )
    respx.get("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs/sanitized-job").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "state": "done",
                    "resultUrl": {"jsonUrl": "https://result.test/result.jsonl"},
                }
            },
        )
    )
    respx.get("https://result.test/result.jsonl").mock(
        return_value=httpx.Response(
            200,
            text=(
                '{"result":{"ocrResults":[{"prunedResult":'
                '{"rec_texts":["page one"]}}]}}\n'
                '{"result":{"ocrResults":[{"prunedResult":'
                '{"rec_texts":["page two"]}}]}}\n'
            ),
        )
    )
    client = PpOcrV6Client(
        base_url="https://paddleocr.aistudio-app.com",
        endpoint="/api/v2/ocr/jobs",
        api_key="secret-token",
    )
    try:
        document = await client.recognize(png)
    finally:
        await client.aclose()

    assert document.plain_text == "page one\n\npage two"
    assert [block.text for block in document.blocks] == ["page one", "page two"]


@pytest.mark.asyncio
@respx.mock
async def test_aistudio_rejects_invalid_result_url(tmp_path: Path) -> None:
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nharmless")
    respx.post("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs").mock(
        return_value=httpx.Response(200, json={"data": {"jobId": "sanitized-job"}})
    )
    respx.get("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs/sanitized-job").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "state": "done",
                    "resultUrl": {"jsonUrl": "file:///private/result.jsonl"},
                }
            },
        )
    )
    client = PpOcrV6Client(
        base_url="https://paddleocr.aistudio-app.com",
        endpoint="/api/v2/ocr/jobs",
        api_key="secret-token",
    )
    try:
        with pytest.raises(Exception, match="malformed response"):
            await client.recognize(png)
    finally:
        await client.aclose()


@pytest.mark.asyncio
@respx.mock
async def test_aistudio_polling_has_bounded_deadline(tmp_path: Path) -> None:
    png = tmp_path / "sample.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nharmless")
    respx.post("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs").mock(
        return_value=httpx.Response(200, json={"data": {"jobId": "sanitized-job"}})
    )
    respx.get("https://paddleocr.aistudio-app.com/api/v2/ocr/jobs/sanitized-job").mock(
        return_value=httpx.Response(200, json={"data": {"state": "pending"}})
    )
    client = PpOcrV6Client(
        base_url="https://paddleocr.aistudio-app.com",
        endpoint="/api/v2/ocr/jobs",
        api_key="secret-token",
        timeout_seconds=0,
    )
    try:
        with pytest.raises(Exception, match="timed out"):
            await client.recognize(png)
    finally:
        await client.aclose()
