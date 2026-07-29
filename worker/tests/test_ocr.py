from __future__ import annotations

from capturenote_worker.ocr import normalize_pp_ocr_v6, normalize_vl16


def test_pp_ocr_normalizes_reading_order_and_metadata() -> None:
    fixture = {
        "requestId": "req-sanitized",
        "result": {
            "ocrResults": [
                {
                    "prunedResult": {
                        "rec_texts": ["right", "top", "left"],
                        "rec_scores": [0.8, 0.9, 0.7],
                        "rec_boxes": [[100, 50, 150, 70], [10, 10, 50, 30], [5, 50, 50, 70]],
                    }
                }
            ]
        },
    }

    document = normalize_pp_ocr_v6(fixture)

    assert document.plain_text == "top\nleft\nright"
    assert document.request_id == "req-sanitized"
    assert document.blocks[0].confidence == 0.9


def test_vl_preserves_meaningful_blank_lines_and_trims_trailing_space() -> None:
    fixture = {"result": {"layoutParsingResults": [{"markdown": {"text": "Title  \n\nBody  "}}]}}

    document = normalize_vl16(fixture)

    assert document.plain_text == "Title\n\nBody"
