from __future__ import annotations

import time
from typing import Any

import httpx

from capturenote_worker.http import ProviderError, raise_redacted, request_with_retry
from capturenote_worker.logging import SafeLogger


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
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": prompt},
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
            data: Any = response.json()
            request_id_value = (
                data.get("id") or response.headers.get("x-request-id", "")
                if isinstance(data, dict)
                else response.headers.get("x-request-id", "")
            )
            request_id = request_id_value if isinstance(request_id_value, str) else ""
            self._log_response(response, started, request_id)
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("LLM provider returned a malformed response") from exc
        if not isinstance(content, str) or not content.strip():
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
