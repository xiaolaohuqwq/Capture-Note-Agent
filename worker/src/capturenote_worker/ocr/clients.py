from __future__ import annotations

import base64
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import httpx

from capturenote_worker.http import ProviderError, raise_redacted, request_with_retry
from capturenote_worker.models import OcrDocument

from .normalize import normalize_pp_ocr_v6, normalize_vl16


def _auth_headers(scheme: str, api_key: str) -> dict[str, str]:
    normalized = scheme.strip().lower()
    if normalized == "bearer":
        return {"Authorization": f"Bearer {api_key}"}
    if normalized in {"token", "x-token"}:
        return {"token": api_key}
    if normalized in {"x-api-key", "apikey"}:
        return {"X-API-Key": api_key}
    if normalized in {"none", ""}:
        return {}
    raise ValueError("unsupported OCR authentication scheme")


class _PaddleClient:
    def __init__(
        self,
        *,
        base_url: str,
        endpoint: str,
        api_key: str,
        auth_scheme: str = "Bearer",
        timeout_seconds: float = 60,
        client: httpx.AsyncClient | None = None,
        model: str,
        normalize: Callable[[Mapping[str, Any], str], OcrDocument],
        extra_payload: Mapping[str, object] | None = None,
    ) -> None:
        self.url = base_url.rstrip("/") + endpoint
        self.headers = _auth_headers(auth_scheme, api_key)
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None
        self.model = model
        self._normalize = normalize
        self._extra_payload = dict(extra_payload or {})

    async def recognize(self, png_path: Path) -> OcrDocument:
        png = await _read_png(png_path)
        payload: dict[str, object] = {
            "file": base64.b64encode(png).decode("ascii"),
            "fileType": 1,
            **self._extra_payload,
        }

        async def send() -> httpx.Response:
            return await self._client.post(self.url, headers=self.headers, json=payload)

        response = await request_with_retry(send)
        raise_redacted(response, "OCR provider")
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError("OCR provider returned malformed JSON") from exc
        if not isinstance(data, Mapping):
            raise ProviderError("OCR provider returned a malformed response")
        return self._normalize(data, self.model)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


async def _read_png(path: Path) -> bytes:
    import asyncio

    data = await asyncio.to_thread(path.read_bytes)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("capture artifact is not a PNG")
    return data


class PpOcrV6Client(_PaddleClient):
    def __init__(
        self,
        *,
        base_url: str,
        endpoint: str,
        api_key: str,
        auth_scheme: str = "Bearer",
        timeout_seconds: float = 60,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            endpoint=endpoint,
            api_key=api_key,
            auth_scheme=auth_scheme,
            timeout_seconds=timeout_seconds,
            client=client,
            model="PP-OCRv6",
            normalize=normalize_pp_ocr_v6,
        )


class PaddleOcrVl16Client(_PaddleClient):
    def __init__(
        self,
        *,
        base_url: str,
        endpoint: str,
        api_key: str,
        auth_scheme: str = "Bearer",
        timeout_seconds: float = 60,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            endpoint=endpoint,
            api_key=api_key,
            auth_scheme=auth_scheme,
            timeout_seconds=timeout_seconds,
            client=client,
            model="PaddleOCR-VL-1.6",
            normalize=normalize_vl16,
            extra_payload={"visualize": False, "returnMarkdownImages": False},
        )
