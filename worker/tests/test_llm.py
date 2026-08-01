from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from capturenote_worker.http import ProviderError
from capturenote_worker.llm import OpenAiCompatibleClient
from capturenote_worker.logging import SafeLogger
from capturenote_worker.models import ForegroundWindowContext, NormalizedBounds, SceneType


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


@pytest.mark.asyncio
@respx.mock
async def test_agent_analysis_parses_scene_assets_and_schedule() -> None:
    route = respx.post("https://provider.test/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"summary":"note","scene_type":"Chat","url":"",'
                                '"favicon_asset":"","speaker_avatar_asset":"avatar.png",'
                                '"chat_name":"Team","schedule_message":"Meet at 15:00"}'
                            )
                        }
                    }
                ]
            },
        )
    )
    client = OpenAiCompatibleClient(
        base_url="https://provider.test", api_key="secret", model="model"
    )
    try:
        decision = await client.analyze_capture(
            "Meet at 15:00",
            "Team chat",
            ["avatar.png"],
            NormalizedBounds(left=0.4, top=0.2, width=0.3, height=0.3),
            ForegroundWindowContext(
                process_name="QQ",
                title="Team chat",
                bounds=NormalizedBounds(left=0.3, top=0.1, width=0.6, height=0.8),
            ),
            "prompt",
        )
    finally:
        await client.aclose()

    assert decision.scene_type == SceneType.CHAT
    assert decision.speaker_avatar_asset == "avatar.png"
    assert decision.schedule_message == "Meet at 15:00"
    body = route.calls.last.request.content.decode("utf-8")
    assert "AVAILABLE_ASSETS" in body
    assert "avatar.png" in body
    assert "SELECTED_REGION_BOUNDS" in body
    request_json = json.loads(body)
    system_prompt = request_json["messages"][0]["content"]
    assert "even when it is directed" in system_prompt
    assert "to another named person or a group" in system_prompt
    assert "must include that exact person or group target" in system_prompt
    assert "directed to the user or explicitly agreed by the user" not in system_prompt
    assert "user's own actionable item" not in system_prompt
    assert '"process_name": "QQ"' in request_json["messages"][1]["content"]


@pytest.mark.asyncio
@respx.mock
async def test_agent_analysis_accepts_json_with_incorrect_blockquote_envelope() -> None:
    respx.post("https://provider.test/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                '> {\n>   "summary": "> 聊天摘要",\n'
                                '>   "scene_type": "Chat",\n>   "url": "",\n'
                                '>   "favicon_asset": "",\n'
                                '>   "speaker_avatar_asset": "imgs/avatar.jpg",\n'
                                '>   "chat_name": "群聊",\n'
                                '>   "schedule_message": ""\n> }'
                            )
                        }
                    }
                ]
            },
        )
    )
    client = OpenAiCompatibleClient(
        base_url="https://provider.test", api_key="secret", model="model"
    )
    try:
        decision = await client.analyze_capture(
            "聊天内容", "QQ 群聊", ["imgs/avatar.jpg"], None, None, "prompt"
        )
    finally:
        await client.aclose()

    assert decision.summary == "> 聊天摘要"
    assert decision.scene_type == SceneType.CHAT
    assert decision.speaker_avatar_asset == "imgs/avatar.jpg"


@pytest.mark.asyncio
@respx.mock
async def test_agent_analysis_rejects_unstructured_response() -> None:
    respx.post("https://provider.test/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "plain summary"}}]},
        )
    )
    client = OpenAiCompatibleClient(
        base_url="https://provider.test", api_key="secret", model="model"
    )
    try:
        with pytest.raises(ProviderError, match="malformed agent decision"):
            await client.analyze_capture("text", "context", [], None, None, "prompt")
    finally:
        await client.aclose()
