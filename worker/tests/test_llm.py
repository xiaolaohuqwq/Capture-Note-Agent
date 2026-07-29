from __future__ import annotations

import httpx
import pytest
import respx

from capturenote_worker.http import ProviderError
from capturenote_worker.llm import OpenAiCompatibleClient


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
