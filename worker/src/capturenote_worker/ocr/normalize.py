from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import cast

from capturenote_worker.http import ProviderError
from capturenote_worker.models import OcrAsset, OcrBlock, OcrDocument


def _request_id(data: Mapping[str, object]) -> str | None:
    for key in ("requestId", "request_id", "logId", "log_id"):
        value = data.get(key)
        if isinstance(value, (str, int)):
            return str(value)
    return None


def _walk(value: object) -> Iterable[Mapping[str, object]]:
    mapping = _as_string_mapping(value)
    if mapping is not None:
        yield mapping
        for child in mapping.values():
            yield from _walk(child)
        return
    items = _as_object_list(value)
    if items is not None:
        for child in items:
            yield from _walk(child)


def _bounds(value: object) -> tuple[float, float, float, float] | None:
    items = _as_object_list(value)
    if items is None:
        return None
    if len(items) == 4 and all(isinstance(item, (int, float)) for item in items):
        numbers = cast(list[int | float], items)
        return (
            float(numbers[0]),
            float(numbers[1]),
            float(numbers[2]),
            float(numbers[3]),
        )
    points = [_point(item) for item in items]
    if points and all(point is not None for point in points):
        valid_points = [point for point in points if point is not None]
        xs = [point[0] for point in valid_points]
        ys = [point[1] for point in valid_points]
        return min(xs), min(ys), max(xs), max(ys)
    return None


def _point(value: object) -> tuple[float, float] | None:
    items = _as_object_list(value)
    if (
        items is None
        or len(items) < 2
        or not isinstance(items[0], (int, float))
        or not isinstance(items[1], (int, float))
    ):
        return None
    return float(items[0]), float(items[1])


def _sort_blocks(blocks: list[OcrBlock], tolerance: float = 8.0) -> list[OcrBlock]:
    if not blocks or any(block.bounds is None for block in blocks):
        return blocks

    def key(block: OcrBlock) -> tuple[int, float]:
        assert block.bounds is not None
        return round(block.bounds[1] / tolerance), block.bounds[0]

    return sorted(blocks, key=key)


def normalize_pp_ocr_v6(data: Mapping[str, object], model: str = "PP-OCRv6") -> OcrDocument:
    blocks: list[OcrBlock] = []
    for node in _walk(data):
        raw_texts = _as_object_list(node.get("rec_texts"))
        if raw_texts is None or not all(isinstance(text, str) for text in raw_texts):
            continue
        texts = cast(list[str], raw_texts)
        scores = _as_object_list(node.get("rec_scores"))
        boxes = _as_object_list(node.get("rec_boxes") or node.get("dt_polys"))
        for index, raw_text in enumerate(texts):
            text = raw_text.rstrip()
            if not text:
                continue
            confidence = None
            score = scores[index] if scores is not None and index < len(scores) else None
            if isinstance(score, (int, float)):
                confidence = float(score)
            bounds = _bounds(boxes[index]) if boxes is not None and index < len(boxes) else None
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


def normalize_vl16(data: Mapping[str, object], model: str = "PaddleOCR-VL-1.6") -> OcrDocument:
    headers: list[str] = []
    candidates: list[str] = []
    for node in _walk(data):
        label = node.get("block_label") or node.get("blockLabel")
        content = node.get("block_content") or node.get("blockContent")
        if (
            isinstance(label, str)
            and label.casefold() == "header"
            and isinstance(content, str)
            and content.strip()
        ):
            headers.append(content)
        markdown = node.get("markdown")
        if isinstance(markdown, str):
            candidates.append(markdown)
        else:
            markdown_mapping = _as_string_mapping(markdown)
            if markdown_mapping is not None and isinstance(markdown_mapping.get("text"), str):
                candidates.append(cast(str, markdown_mapping["text"]))
        for key in ("markdownText", "plain_text", "plainText"):
            candidate = node.get(key)
            if isinstance(candidate, str):
                candidates.append(candidate)
    normalized = (
        "\n".join(line.rstrip() for line in item.strip().splitlines())
        for item in [*headers, *candidates]
    )
    plain_text = "\n\n".join(dict.fromkeys(item for item in normalized if item)).strip()
    if not plain_text:
        return normalize_pp_ocr_v6(data, model=model)
    return OcrDocument(
        plain_text=plain_text,
        blocks=[OcrBlock(text=plain_text)],
        model=model,
        request_id=_request_id(data),
        assets=_extract_assets(data),
    )


def _extract_assets(data: Mapping[str, object]) -> list[OcrAsset]:
    assets: list[OcrAsset] = []
    seen: set[str] = set()
    for node in _walk(data):
        for field in ("images", "outputImages"):
            images = _as_string_mapping(node.get(field))
            if images is None:
                continue
            for raw_name, value in images.items():
                name = raw_name.strip()
                if not name or name in seen:
                    continue
                asset = _parse_asset(name, value)
                if asset is not None:
                    assets.append(asset)
                    seen.add(name)
    return assets


def _parse_asset(name: str, value: object) -> OcrAsset | None:
    media_type = _media_type_from_name(name)
    data_base64: str | None = None
    url: str | None = None
    bounds = None

    if isinstance(value, str):
        data_base64, url, media_type = _parse_asset_string(value, media_type)
    else:
        mapping = _as_string_mapping(value)
        if mapping is None:
            return None
        bounds = _bounds(mapping.get("bounds") or mapping.get("bbox") or mapping.get("box"))
        declared_type = mapping.get("media_type") or mapping.get("mime_type")
        if isinstance(declared_type, str) and declared_type.startswith("image/"):
            media_type = declared_type
        for key in ("data", "base64", "image", "image_base64", "url", "path"):
            candidate = mapping.get(key)
            if isinstance(candidate, str) and candidate.strip():
                data_base64, url, media_type = _parse_asset_string(candidate, media_type)
                if data_base64 is not None or url is not None:
                    break

    if data_base64 is None and url is None:
        return None
    return OcrAsset(
        name=name,
        media_type=media_type,
        data_base64=data_base64,
        url=url,
        bounds=bounds,
    )


def _parse_asset_string(value: str, fallback_media_type: str) -> tuple[str | None, str | None, str]:
    stripped = value.strip()
    if stripped.startswith("data:image/") and ";base64," in stripped:
        header, encoded = stripped.split(",", 1)
        return encoded, None, header[5:].split(";", 1)[0]
    if stripped.startswith(("https://", "http://")):
        return None, stripped, fallback_media_type
    if len(stripped) >= 32 and all(
        character.isalnum() or character in "+/=_-\r\n" for character in stripped
    ):
        return stripped, None, fallback_media_type
    return None, None, fallback_media_type


def _media_type_from_name(name: str) -> str:
    lowered = name.lower()
    if lowered.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lowered.endswith(".webp"):
        return "image/webp"
    return "image/png"


def _as_string_mapping(value: object) -> Mapping[str, object] | None:
    if not isinstance(value, Mapping):
        return None
    untyped = cast(Mapping[object, object], value)
    if not all(isinstance(key, str) for key in untyped):
        return None
    return cast(Mapping[str, object], untyped)


def _as_object_list(value: object) -> list[object] | None:
    if not isinstance(value, list):
        return None
    return cast(list[object], value)
