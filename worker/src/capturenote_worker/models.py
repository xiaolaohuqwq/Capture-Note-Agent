from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator


class OcrMode(StrEnum):
    PP_OCR_V6 = "PpOcrV6"
    PADDLE_OCR_VL_16 = "PaddleOcrVl16"
    CUSTOM = "Custom"


class JobStage(StrEnum):
    CAPTURED = "Captured"
    IMAGE_SAVED = "ImageSaved"
    OCR_COMPLETED = "OcrCompleted"
    TEXT_SAVED = "TextSaved"
    LLM_COMPLETED = "LlmCompleted"
    NOTE_APPENDED = "NoteAppended"


class OcrBlock(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    confidence: float | None = None
    bounds: tuple[float, float, float, float] | None = None


class OcrDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    plain_text: str
    blocks: list[OcrBlock]
    model: str
    request_id: str | None = None


class PreparedCapture(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: str
    captured_at: datetime
    screenshot_path: Path
    text_path: Path
    note_path: Path
    screenshot_file: str
    text_file: str


class PendingJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    job_id: str
    captured_at: datetime
    updated_at: datetime
    stage: JobStage
    ocr_model: str
    llm_model: str
    screenshot_path: Path
    text_path: Path
    note_path: Path
    last_error: str | None = None


class CaptureResult(BaseModel):
    job_id: str
    summary: str
    screenshot_path: Path
    text_path: Path
    note_path: Path


class OcrRuntimeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: OcrMode = OcrMode.PP_OCR_V6
    base_url: AnyHttpUrl
    endpoint: str
    api_key: str = ""
    auth_scheme: Literal["Bearer", "token", "X-API-Key", "None"] = "Bearer"
    timeout_seconds: float = Field(default=60, ge=5, le=300)

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        if not value.startswith("/") or "?" in value or "#" in value:
            raise ValueError("endpoint must be an absolute URL path")
        return value


class LlmRuntimeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: AnyHttpUrl
    api_key: str = ""
    model: str = Field(min_length=1, max_length=256)
    timeout_seconds: float = Field(default=60, ge=5, le=300)


class OcrClient(Protocol):
    async def recognize(self, png_path: Path) -> OcrDocument: ...


class LlmClient(Protocol):
    async def summarize(self, ocr_text: str, prompt: str) -> str: ...


class CaptureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(min_length=6, max_length=64)
    ocr: OcrRuntimeConfig
    llm: LlmRuntimeConfig
    prompt: str
    note_template: str
    max_ocr_characters_for_llm: int = Field(default=50_000, ge=100, le=2_000_000)
