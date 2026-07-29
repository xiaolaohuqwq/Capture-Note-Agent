from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from capturenote_worker.http import ProviderError
from capturenote_worker.models import OcrBlock, OcrDocument


def _request_id(data: Mapping[str, Any]) -> str | None:
    for key in ("requestId", "request_id", "logId", "log_id"):
        value = data.get(key)
        if isinstance(value, (str, int)):
            return str(value)
    return None


def _walk(value: Any) -> Iterable[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _bounds(value: Any) -> tuple[float, float, float, float] | None:
    if (
        isinstance(value, list)
        and len(value) == 4
        and all(isinstance(x, (int, float)) for x in value)
    ):
        return tuple(float(x) for x in value)  # type: ignore[return-value]
    if (
        isinstance(value, list)
        and value
        and all(isinstance(x, list) and len(x) >= 2 for x in value)
    ):
        xs = [float(point[0]) for point in value]
        ys = [float(point[1]) for point in value]
        return min(xs), min(ys), max(xs), max(ys)
    return None


def _sort_blocks(blocks: list[OcrBlock], tolerance: float = 8.0) -> list[OcrBlock]:
    if not blocks or any(block.bounds is None for block in blocks):
        return blocks

    def key(block: OcrBlock) -> tuple[int, float]:
        assert block.bounds is not None
        return round(block.bounds[1] / tolerance), block.bounds[0]

    return sorted(blocks, key=key)


def normalize_pp_ocr_v6(data: Mapping[str, Any], model: str = "PP-OCRv6") -> OcrDocument:
    blocks: list[OcrBlock] = []
    for node in _walk(data):
        texts = node.get("rec_texts")
        if not isinstance(texts, list) or not all(isinstance(text, str) for text in texts):
            continue
        scores = node.get("rec_scores")
        boxes = node.get("rec_boxes") or node.get("dt_polys")
        for index, raw_text in enumerate(texts):
            text = raw_text.rstrip()
            if not text:
                continue
            confidence = None
            if (
                isinstance(scores, list)
                and index < len(scores)
                and isinstance(scores[index], (int, float))
            ):
                confidence = float(scores[index])
            bounds = (
                _bounds(boxes[index]) if isinstance(boxes, list) and index < len(boxes) else None
            )
            blocks.append(OcrBlock(text=text, confidence=confidence, bounds=bounds))
        if blocks:
            break

    if not blocks:
        for node in _walk(data):
            text = node.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            confidence_raw = node.get("confidence") or node.get("score")
            confidence = float(confidence_raw) if isinstance(confidence_raw, (int, float)) else None
            bounds = _bounds(node.get("bounds") or node.get("box") or node.get("points"))
            blocks.append(OcrBlock(text=text.rstrip(), confidence=confidence, bounds=bounds))

    blocks = _sort_blocks(blocks)
    plain_text = "\n".join(block.text for block in blocks).strip()
    if not plain_text:
        raise ProviderError("OCR provider returned an empty successful result")
    return OcrDocument(
        plain_text=plain_text,
        blocks=blocks,
        model=model,
        request_id=_request_id(data),
    )


def normalize_vl16(data: Mapping[str, Any], model: str = "PaddleOCR-VL-1.6") -> OcrDocument:
    candidates: list[str] = []
    for node in _walk(data):
        markdown = node.get("markdown")
        if isinstance(markdown, str):
            candidates.append(markdown)
        elif isinstance(markdown, Mapping) and isinstance(markdown.get("text"), str):
            candidates.append(markdown["text"])
        for key in ("markdownText", "plain_text", "plainText"):
            if isinstance(node.get(key), str):
                candidates.append(node[key])
    normalized = [
        "\n".join(line.rstrip() for line in item.strip().splitlines()) for item in candidates
    ]
    plain_text = "\n\n".join(item for item in normalized if item).strip()
    if not plain_text:
        return normalize_pp_ocr_v6(data, model=model)
    return OcrDocument(
        plain_text=plain_text,
        blocks=[OcrBlock(text=plain_text)],
        model=model,
        request_id=_request_id(data),
    )
