from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator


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


class SceneType(StrEnum):
    WEB = "Web"
    CHAT = "Chat"
    OTHER = "Other"


class NormalizedBounds(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def validate_edges(self) -> NormalizedBounds:
        if self.left + self.width > 1.000001 or self.top + self.height > 1.000001:
            raise ValueError("normalized bounds must remain inside the screenshot")
        return self


class ForegroundWindowContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    process_name: str = Field(default="", max_length=256)
    title: str = Field(default="", max_length=4096)
    bounds: NormalizedBounds


class OcrAsset(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    media_type: str = "image/png"
    data_base64: str | None = None
    url: str | None = None
    bounds: tuple[float, float, float, float] | None = None


def _empty_ocr_assets() -> list[OcrAsset]:
    return []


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
    assets: list[OcrAsset] = Field(default_factory=_empty_ocr_assets)


class PreparedCapture(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: str
    captured_at: datetime
    screenshot_path: Path
    context_screenshot_path: Path
    text_path: Path
    context_text_path: Path
    note_path: Path
    screenshot_file: str
    context_screenshot_file: str
    text_file: str
    context_text_file: str
    context_assets_directory: Path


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
    context_screenshot_path: Path | None = None
    text_path: Path
    context_text_path: Path | None = None
    note_path: Path
    selection_bounds: NormalizedBounds | None = None
    foreground_window: ForegroundWindowContext | None = None
    last_error: str | None = None


class CaptureResult(BaseModel):
    job_id: str
    summary: str
    scene_type: SceneType = SceneType.OTHER
    schedule_message: str = ""
    schedule_action_succeeded: bool | None = None
    schedule_action_error: str = ""
    screenshot_path: Path
    context_screenshot_path: Path | None = None
    text_path: Path
    note_path: Path


class AgentDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=100_000)
    scene_type: SceneType = SceneType.OTHER
    url: str = Field(default="", max_length=2048)
    favicon_asset: str = Field(default="", max_length=512)
    speaker_avatar_asset: str = Field(default="", max_length=512)
    chat_name: str = Field(default="", max_length=512)
    schedule_message: str = Field(default="", max_length=2000)


class ScheduleCommandConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    mode: Literal["Graph", "Custom"] = "Custom"
    command_template: str = '["todo", "add", "{{message}}"]'
    timeout_seconds: float = Field(default=30, ge=1, le=300)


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

    async def analyze_capture(
        self,
        selected_text: str,
        context_text: str,
        asset_names: list[str],
        selection_bounds: NormalizedBounds | None,
        foreground_window: ForegroundWindowContext | None,
        prompt: str,
    ) -> AgentDecision: ...


class CaptureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(min_length=6, max_length=64)
    ocr: OcrRuntimeConfig
    context_ocr: OcrRuntimeConfig | None = None
    llm: LlmRuntimeConfig
    prompt: str
    note_template: str
    schedule: ScheduleCommandConfig = Field(default_factory=ScheduleCommandConfig)
    max_ocr_characters_for_llm: int = Field(default=50_000, ge=100, le=2_000_000)
