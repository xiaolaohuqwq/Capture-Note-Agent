from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from capturenote_worker.http import ProviderError
from capturenote_worker.llm import OpenAiCompatibleClient
from capturenote_worker.logging import SafeLogger


@pytest.mark.asyncio
@respx.mock
async def test_custom_v1_url_unicode_payload_and_content() -> None:
    route = respx.post("https://provider.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": "  摘要  "}}]})
    )
    client = OpenAiCompatibleClient(
        base_url="https://provider.test/v1/", api_key="secret", model="model-x"
    )
    try:
        result = await client.summarize("中文 OCR", "系统提示")
    finally:
        await client.aclose()

    assert result == "摘要"
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer secret"
    assert "<ocr_text>" in request.content.decode("utf-8")
    assert "中文 OCR" in request.content.decode("utf-8")


@pytest.mark.asyncio
@respx.mock
async def test_unauthorized_is_not_retried_and_is_redacted() -> None:
    route = respx.post("https://api.deepseek.com/chat/completions").mock(
        return_value=httpx.Response(401, json={"error": "secret echoed by provider"})
    )
    client = OpenAiCompatibleClient(
        base_url="https://api.deepseek.com", api_key="secret", model="deepseek-chat"
    )
    try:
        with pytest.raises(ProviderError, match="credentials") as error:
            await client.summarize("private", "prompt")
    finally:
        await client.aclose()

    assert len(route.calls) == 1
    assert "secret" not in str(error.value)


@pytest.mark.asyncio
@respx.mock
async def test_transient_response_retries_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("capturenote_worker.http.asyncio.sleep", no_sleep)
    route = respx.post("https://provider.test/chat/completions").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(503),
            httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
        ]
    )
    client = OpenAiCompatibleClient(
        base_url="https://provider.test", api_key="secret", model="model"
    )
    try:
        assert await client.summarize("text", "prompt") == "ok"
    finally:
        await client.aclose()
    assert len(route.calls) == 3


@pytest.mark.asyncio
@respx.mock
async def test_any_5xx_status_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("capturenote_worker.http.asyncio.sleep", no_sleep)
    route = respx.post("https://provider.test/chat/completions").mock(
        side_effect=[
            httpx.Response(599),
            httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
        ]
    )
    client = OpenAiCompatibleClient(
        base_url="https://provider.test", api_key="secret", model="model"
    )
    try:
        assert await client.summarize("text", "prompt") == "ok"
    finally:
        await client.aclose()
    assert len(route.calls) == 2


@pytest.mark.asyncio
@respx.mock
async def test_http_log_contains_metadata_not_private_content(tmp_path: Path) -> None:
    respx.post("https://provider.test/chat/completions").mock(
        return_value=httpx.Response(
            200,
            headers={"x-request-id": "provider-private-id"},
            json={"choices": [{"message": {"content": "private summary"}}]},
        )
    )
    client = OpenAiCompatibleClient(
        base_url="https://provider.test",
        api_key="secret-key",
        model="model",
        logger=SafeLogger(tmp_path),
    )
    try:
        await client.summarize("private OCR", "private prompt")
    finally:
        await client.aclose()

    log = next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")
    assert '"category":"llm_http"' in log
    assert '"status":200' in log
    assert "provider-private-id" not in log
    assert "private OCR" not in log
    assert "private prompt" not in log
    assert "private summary" not in log
    assert "secret-key" not in log
