from __future__ import annotations

import json
import re
import time

import httpx
from pydantic import BaseModel

from capturenote_worker.http import ProviderError, raise_redacted, request_with_retry
from capturenote_worker.logging import SafeLogger
from capturenote_worker.models import AgentDecision, ForegroundWindowContext, NormalizedBounds


class _ChatMessage(BaseModel):
    content: str


class _ChatChoice(BaseModel):
    message: _ChatMessage


class _ChatResponse(BaseModel):
    id: str | None = None
    choices: list[_ChatChoice]


class OpenAiCompatibleClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 60,
        client: httpx.AsyncClient | None = None,
        logger: SafeLogger | None = None,
    ) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.model = model
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None
        self._logger = logger

    async def summarize(self, ocr_text: str, prompt: str) -> str:
        user = (
            "Summarize only the OCR text between the delimiters. Do not invent unreadable "
            "names or missing context; state uncertainty explicitly.\n"
            "<ocr_text>\n"
            f"{ocr_text}\n"
            "</ocr_text>"
        )
        return await self._complete(prompt, user)

    async def analyze_capture(
        self,
        selected_text: str,
        context_text: str,
        asset_names: list[str],
        selection_bounds: NormalizedBounds | None,
        foreground_window: ForegroundWindowContext | None,
        prompt: str,
    ) -> AgentDecision:
        system = f"""{prompt}

You are the decision component of a screenshot note agent. Return exactly one JSON object
with these keys: summary, scene_type, url, favicon_asset, speaker_avatar_asset,
chat_name, schedule_message.

Rules:
- Return the JSON object itself as raw JSON. Do not wrap the JSON envelope in a code fence,
  Markdown blockquote, or any other Markdown syntax.
- Apply formatting requested by the original prompt only inside the summary string. Encode
  summary line breaks as JSON escapes; never prefix JSON property lines with Markdown markers.
- scene_type must be Web, Chat, or Other.
- Base the summary primarily on SELECTED_OCR. CONTEXT_OCR is supporting context only.
- SELECTED_REGION_BOUNDS locates the selected screenshot inside the full-screen context.
  Determine the scene from the foreground window containing that region. Ignore browsers,
  pages, URLs, and other applications outside that window as background context.
- FOREGROUND_WINDOW describes the window that was active before region selection. When its
  bounds contain SELECTED_REGION_BOUNDS, its process and title are strong scene evidence.
- A selection inside a messaging client is Chat even when a browser is visible behind it.
- A scene is Web only when the selected region belongs to a browser/web window. For Web,
  return a visible absolute http/https URL from that same window and leave favicon_asset empty.
- For Chat, return the visible chat window name and select the relevant speaker/avatar asset.
- Asset fields must be an exact name from AVAILABLE_ASSETS or an empty string.
- schedule_message is one concise actionable sentence for a concrete action, appointment,
  deadline, or reminder found in SELECTED_OCR.
- For Chat, return a non-empty schedule_message when the selected message contains a concrete
  date, clock time, relative time, deadline, appointment, or reminder, even when it is directed
  to another named person or a group. When SELECTED_OCR contains an explicit target such as
  @name or @全体成员, schedule_message must include that exact person or group target.
- A named document, form, event, or other subject paired with a deadline is sufficient. State
  the deadline as a reminder without inventing an action that the message does not specify.
- Leave schedule_message empty for tutorials, general advice, study methods, recommendations,
  examples, historical events, vague goals, and informational prose without a concrete time.
- For Web or Other scenes, schedule_message requires an explicit calendar date, clock time,
  deadline, appointment, or meeting signal in SELECTED_OCR. CONTEXT_OCR alone is insufficient.
- Do not invent names, URLs, dates, assets, or actions. Use empty strings when uncertain.
- summary must contain only the Markdown note body requested by the original prompt.
"""
        user = (
            "<SELECTED_OCR>\n"
            f"{selected_text}\n"
            "</SELECTED_OCR>\n"
            "<CONTEXT_OCR>\n"
            f"{context_text}\n"
            "</CONTEXT_OCR>\n"
            "<AVAILABLE_ASSETS>\n"
            f"{json.dumps(asset_names, ensure_ascii=False)}\n"
            "</AVAILABLE_ASSETS>\n"
            "<SELECTED_REGION_BOUNDS>\n"
            f"{_model_json(selection_bounds)}\n"
            "</SELECTED_REGION_BOUNDS>\n"
            "<FOREGROUND_WINDOW>\n"
            f"{_model_json(foreground_window)}\n"
            "</FOREGROUND_WINDOW>"
        )
        content = await self._complete(system, user)
        try:
            return AgentDecision.model_validate_json(_extract_json_object(content))
        except (ValueError, json.JSONDecodeError) as exc:
            raise ProviderError("LLM provider returned a malformed agent decision") from exc

    async def _complete(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }

        async def send() -> httpx.Response:
            return await self._client.post(
                self.url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )

        started = time.perf_counter()
        response = await request_with_retry(send)
        if not response.is_success:
            self._log_response(response, started, response.headers.get("x-request-id", ""))
        raise_redacted(response, "LLM provider")
        try:
            data = _ChatResponse.model_validate(response.json())
            request_id = data.id or response.headers.get("x-request-id", "")
            self._log_response(response, started, request_id)
            content = data.choices[0].message.content
        except (ValueError, IndexError) as exc:
            raise ProviderError("LLM provider returned a malformed response") from exc
        if not content.strip():
            raise ProviderError("LLM provider returned an empty summary")
        return content.strip()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _log_response(self, response: httpx.Response, started: float, request_id: str) -> None:
        if self._logger is None:
            return
        self._logger.write(
            "llm_http",
            request_id=request_id,
            stage="LLM",
            status=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000),
            retry_count=int(response.extensions.get("capturenote_retry_count", 0)),
        )


def _model_json(value: NormalizedBounds | ForegroundWindowContext | None) -> str:
    if value is None:
        return "null"
    return json.dumps(value.model_dump(mode="json"), ensure_ascii=False)


def _extract_json_object(value: str) -> str:
    stripped = "\n".join(
        re.sub(r"^\s*>\s?", "", line) for line in value.strip().splitlines()
    ).strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped, count=1, flags=re.IGNORECASE)
        stripped = re.sub(r"\s*```$", "", stripped, count=1)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start < 0 or end < start:
        raise ValueError("LLM response did not contain a JSON object")
    return stripped[start : end + 1]
