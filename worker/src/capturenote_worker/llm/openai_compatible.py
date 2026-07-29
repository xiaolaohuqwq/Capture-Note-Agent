from __future__ import annotations

import httpx

from capturenote_worker.http import ProviderError, raise_redacted, request_with_retry


class OpenAiCompatibleClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 60,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.model = model
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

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

        response = await request_with_retry(send)
        raise_redacted(response, "LLM provider")
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("LLM provider returned a malformed response") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("LLM provider returned an empty summary")
        return content.strip()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
