# OCR API contracts

The configured hosted PaddleOCR contract has not yet been verified against sanitized real responses. The implementation supports the official self-hosted request shapes (`POST /ocr` and `POST /layout-parsing`, base64 `file`, `fileType: 1`) and keeps endpoint and authentication fields configurable.

Before release acceptance, record the selected provider, documentation URL, exact endpoints/authentication, size/rate/timeout limits, and sanitized success/error fixtures for PP-OCRv6 and PaddleOCR-VL-1.6. Parser tests must then be pinned to those fixtures. No private image, OCR text, or credential may be checked in.
