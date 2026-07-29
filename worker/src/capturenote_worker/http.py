from __future__ import annotations

import asyncio
import email.utils
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import httpx

TRANSIENT_STATUSES = {408, 409, 429}


class ProviderError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
            return max(0.0, (parsed - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError):
            return None


async def request_with_retry(
    operation: Callable[[], Awaitable[httpx.Response]], *, max_retries: int = 2
) -> httpx.Response:
    for attempt in range(max_retries + 1):
        try:
            response = await operation()
        except (httpx.NetworkError, httpx.TimeoutException) as exc:
            if attempt >= max_retries:
                raise ProviderError("provider connection failed after retries") from exc
            await asyncio.sleep((2**attempt) * 0.25 + random.uniform(0, 0.1))
            continue
        if (
            response.status_code not in TRANSIENT_STATUSES
            and not 500 <= response.status_code <= 599
        ):
            response.extensions["capturenote_retry_count"] = attempt
            return response
        if attempt >= max_retries:
            response.extensions["capturenote_retry_count"] = attempt
            return response
        delay = retry_after_seconds(response)
        await asyncio.sleep(
            delay if delay is not None else (2**attempt) * 0.25 + random.uniform(0, 0.1)
        )
    raise AssertionError("retry loop exhausted unexpectedly")


def raise_redacted(response: httpx.Response, provider: str) -> None:
    if response.is_success:
        return
    status = response.status_code
    if status in {401, 403}:
        message = f"{provider} rejected the configured credentials (HTTP {status})"
    elif status == 429:
        message = f"{provider} rate limit exceeded (HTTP 429)"
    else:
        message = f"{provider} request failed (HTTP {status})"
    raise ProviderError(message, status_code=status)
