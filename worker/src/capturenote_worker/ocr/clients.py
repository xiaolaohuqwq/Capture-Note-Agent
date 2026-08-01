from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Never, cast
from urllib.parse import quote, urlparse

import httpx

from capturenote_worker.http import ProviderError, raise_redacted, request_with_retry
from capturenote_worker.logging import SafeLogger
from capturenote_worker.models import OcrAsset, OcrDocument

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
        normalize: Callable[[Mapping[str, object], str], OcrDocument],
        extra_payload: Mapping[str, object] | None = None,
        hosted_optional_payload: Mapping[str, object] | None = None,
        logger: SafeLogger | None = None,
    ) -> None:
        self.url = base_url.rstrip("/") + endpoint
        self.headers = _auth_headers(auth_scheme, api_key)
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None
        self.model = model
        self._normalize = normalize
        self._extra_payload = dict(extra_payload or {})
        self._hosted_optional_payload = dict(hosted_optional_payload or {})
        self._timeout_seconds = timeout_seconds
        self._is_hosted_jobs_api = urlparse(self.url).path.rstrip("/").endswith("/jobs")
        self._logger = logger

    async def recognize(self, png_path: Path) -> OcrDocument:
        png = await _read_png(png_path)
        if self._is_hosted_jobs_api:
            document = await self._recognize_hosted(png_path.name, png)
            return await self._hydrate_assets(document)

        document = await self._recognize_self_hosted(png)
        return await self._hydrate_assets(document)

    async def _hydrate_assets(self, document: OcrDocument) -> OcrDocument:
        hydrated: list[OcrAsset] = []
        for asset in document.assets:
            if asset.data_base64 is not None or asset.url is None:
                hydrated.append(asset)
                continue
            started = time.perf_counter()
            try:
                response = await self._client.get(asset.url)
            except httpx.HTTPError:
                self._log_asset_skip(document.request_id, started)
                continue
            if not response.is_success or len(response.content) > 10 * 1024 * 1024:
                self._log_asset_skip(document.request_id, started, response.status_code)
                continue
            media_type = _detect_image_media_type(response.content)
            if media_type is None:
                self._log_asset_skip(document.request_id, started, response.status_code)
                continue
            hydrated.append(
                asset.model_copy(
                    update={
                        "media_type": media_type,
                        "data_base64": base64.b64encode(response.content).decode("ascii"),
                    }
                )
            )
        return document.model_copy(update={"assets": hydrated})

    def _log_asset_skip(
        self,
        request_id: str | None,
        started: float,
        status: int | None = None,
    ) -> None:
        if self._logger is None:
            return
        self._logger.write(
            "ocr_asset_skipped",
            request_id=request_id or "",
            stage="OCR",
            status=status,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )

    async def _recognize_self_hosted(self, png: bytes) -> OcrDocument:
        payload: dict[str, object] = {
            "file": base64.b64encode(png).decode("ascii"),
            "fileType": 1,
            **self._extra_payload,
        }

        async def send() -> httpx.Response:
            return await self._client.post(self.url, headers=self.headers, json=payload)

        started = time.perf_counter()
        response = await request_with_retry(send)
        if not response.is_success:
            self._log_response(response, started, response.headers.get("x-request-id", ""))
        raise_redacted(response, "OCR provider")
        try:
            raw_data: object = response.json()
        except ValueError as exc:
            self._log_response(response, started, response.headers.get("x-request-id", ""))
            raise ProviderError("OCR provider returned malformed JSON") from exc
        data = _as_string_mapping(raw_data)
        if data is None:
            self._log_response(response, started, response.headers.get("x-request-id", ""))
            raise ProviderError("OCR provider returned a malformed response")
        try:
            document = self._normalize(data, self.model)
        except ProviderError:
            self._log_response(response, started, response.headers.get("x-request-id", ""))
            raise
        self._log_response(response, started, document.request_id or "")
        return document

    async def _recognize_hosted(self, filename: str, png: bytes) -> OcrDocument:
        started = time.perf_counter()

        async def submit() -> httpx.Response:
            return await self._client.post(
                self.url,
                headers=self.headers,
                data={
                    "model": self.model,
                    "optionalPayload": json.dumps(
                        self._hosted_optional_payload,
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ),
                },
                files={"file": (filename, png, "image/png")},
            )

        response = await request_with_retry(submit)
        self._raise_for_status(response, started)
        submission = self._response_mapping(response, started)
        submission_data = _as_string_mapping(submission.get("data"))
        if submission_data is None:
            self._malformed(response, started)
        job_id = submission_data.get("jobId")
        if not isinstance(job_id, str) or not job_id.strip():
            self._malformed(response, started)
        job_id = job_id.strip()

        result_url = await self._poll_hosted_job(job_id, started)

        async def download_result() -> httpx.Response:
            return await self._client.get(result_url)

        result_response = await request_with_retry(download_result)
        self._raise_for_status(result_response, started, job_id)
        try:
            document = self._normalize_jsonl(result_response.text, job_id)
        except ProviderError:
            self._log_response(result_response, started, job_id)
            raise
        self._log_response(result_response, started, job_id)
        return document

    async def _poll_hosted_job(self, job_id: str, started: float) -> str:
        poll_url = f"{self.url.rstrip('/')}/{quote(job_id, safe='')}"
        deadline = time.monotonic() + self._timeout_seconds
        while True:

            async def poll() -> httpx.Response:
                return await self._client.get(poll_url, headers=self.headers)

            response = await request_with_retry(poll)
            self._raise_for_status(response, started, job_id)
            envelope = self._response_mapping(response, started, job_id)
            data = _as_string_mapping(envelope.get("data"))
            if data is None:
                self._malformed(response, started, job_id)
            state = data.get("state")
            if state == "done":
                result_urls = _as_string_mapping(data.get("resultUrl"))
                if result_urls is None:
                    self._malformed(response, started, job_id)
                json_url = result_urls.get("jsonUrl")
                if not isinstance(json_url, str) or not _is_http_url(json_url):
                    self._malformed(response, started, job_id)
                return json_url
            if state == "failed":
                self._log_response(response, started, job_id)
                raise ProviderError("OCR hosted job failed")
            if state not in {"pending", "running"}:
                self._malformed(response, started, job_id)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._log_response(response, started, job_id)
                raise ProviderError("OCR hosted job timed out")
            await asyncio.sleep(min(5.0, remaining))

    def _normalize_jsonl(self, value: str, job_id: str) -> OcrDocument:
        documents: list[OcrDocument] = []
        for line in value.splitlines():
            if not line.strip():
                continue
            try:
                raw_payload: object = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ProviderError("OCR provider returned malformed JSONL") from exc
            payload = _as_string_mapping(raw_payload)
            if payload is None:
                raise ProviderError("OCR provider returned malformed JSONL")
            documents.append(self._normalize(payload, self.model))
        if not documents:
            raise ProviderError("OCR provider returned an empty JSONL result")
        return OcrDocument(
            plain_text="\n\n".join(document.plain_text for document in documents),
            blocks=[block for document in documents for block in document.blocks],
            model=self.model,
            request_id=job_id,
            assets=[asset for document in documents for asset in document.assets],
        )

    def _raise_for_status(
        self,
        response: httpx.Response,
        started: float,
        request_id: str = "",
    ) -> None:
        if not response.is_success:
            self._log_response(response, started, request_id)
        raise_redacted(response, "OCR provider")

    def _response_mapping(
        self,
        response: httpx.Response,
        started: float,
        request_id: str = "",
    ) -> Mapping[str, object]:
        try:
            raw_value: object = response.json()
        except ValueError as exc:
            self._log_response(response, started, request_id)
            raise ProviderError("OCR provider returned malformed JSON") from exc
        value = _as_string_mapping(raw_value)
        if value is None:
            self._malformed(response, started, request_id)
        return value

    def _malformed(
        self,
        response: httpx.Response,
        started: float,
        request_id: str = "",
    ) -> Never:
        self._log_response(response, started, request_id)
        raise ProviderError("OCR provider returned a malformed response")

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _log_response(self, response: httpx.Response, started: float, request_id: str) -> None:
        if self._logger is None:
            return
        self._logger.write(
            "ocr_http",
            request_id=request_id,
            stage="OCR",
            status=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000),
            retry_count=int(response.extensions.get("capturenote_retry_count", 0)),
        )


def _detect_image_media_type(content: bytes) -> str | None:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    return None


async def _read_png(path: Path) -> bytes:
    data = await asyncio.to_thread(path.read_bytes)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("capture artifact is not a PNG")
    return data


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _as_string_mapping(value: object) -> Mapping[str, object] | None:
    if not isinstance(value, Mapping):
        return None
    untyped = cast(Mapping[object, object], value)
    if not all(isinstance(key, str) for key in untyped):
        return None
    return cast(Mapping[str, object], untyped)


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
        logger: SafeLogger | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            endpoint=endpoint,
            api_key=api_key,
            auth_scheme=auth_scheme,
            timeout_seconds=timeout_seconds,
            client=client,
            logger=logger,
            model="PP-OCRv6",
            normalize=normalize_pp_ocr_v6,
            hosted_optional_payload={
                "useDocOrientationClassify": False,
                "useDocUnwarping": False,
                "useTextlineOrientation": False,
            },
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
        logger: SafeLogger | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            endpoint=endpoint,
            api_key=api_key,
            auth_scheme=auth_scheme,
            timeout_seconds=timeout_seconds,
            client=client,
            logger=logger,
            model="PaddleOCR-VL-1.6",
            normalize=normalize_vl16,
            hosted_optional_payload={
                "useDocOrientationClassify": False,
                "useDocUnwarping": False,
                "useChartRecognition": False,
            },
        )
