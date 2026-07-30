from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .local_data import local_data_root
from .models import OcrMode
from .notes import DEFAULT_TEMPLATE, NoteTemplateValidator

DEFAULT_PROMPT = (
    "You turn OCR text from a message screenshot into a concise Chinese note sentence. "
    "Preserve decisions, factual claims, disagreements, and actionable items. "
    "Do not invent missing context or silently correct uncertain names. Return only "
    'the note body in Markdown; do not add a title or code fence. You must prepend "> " '
    "to the beginning of EVERY single line in your response."
)


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: int = 1
    notes_root: Path | None = None
    ui_language: Literal["zh-CN", "en-US"] = "zh-CN"
    hotkey: str = "Ctrl+Shift+K"
    ocr_mode: OcrMode = OcrMode.PP_OCR_V6
    ocr_base_url: str = "https://paddleocr.aistudio-app.com"
    pp_ocr_v6_endpoint: str = "/api/v2/ocr/jobs"
    paddle_ocr_vl16_endpoint: str = "/api/v2/ocr/jobs"
    ocr_auth_scheme: Literal["Bearer", "token", "X-API-Key", "None"] = "Bearer"
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-v4-flash"
    llm_prompt: str = DEFAULT_PROMPT
    note_template: str = DEFAULT_TEMPLATE
    max_ocr_characters_for_llm: int = Field(default=50_000, ge=100, le=2_000_000)

    @field_validator("ocr_base_url", "llm_base_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        value = value.rstrip("/")
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("must be an absolute HTTP(S) URL")
        return value

    @field_validator("pp_ocr_v6_endpoint", "paddle_ocr_vl16_endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        if not value.startswith("/") or "?" in value or "#" in value:
            raise ValueError("endpoint must be an absolute URL path")
        return value

    @field_validator("llm_model", "llm_prompt")
    @classmethod
    def validate_non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value cannot be empty")
        return value.strip()

    @field_validator("hotkey")
    @classmethod
    def validate_hotkey(cls, value: str) -> str:
        parts = [part.strip() for part in value.split("+") if part.strip()]
        modifiers = [
            part.upper() for part in parts if part.upper() in {"CTRL", "ALT", "SHIFT", "WIN"}
        ]
        keys = [
            part.upper() for part in parts if part.upper() not in {"CTRL", "ALT", "SHIFT", "WIN"}
        ]
        valid_key = len(keys) == 1 and (
            bool(re.fullmatch(r"[A-Z0-9]", keys[0]))
            or bool(re.fullmatch(r"F(?:[1-9]|1[0-9]|2[0-4])", keys[0]))
        )
        if not modifiers or len(modifiers) != len(set(modifiers)) or not valid_key:
            raise ValueError(
                "hotkey requires unique modifiers and one letter, number, or F1-F24 key"
            )
        return "+".join(parts)

    @field_validator("note_template")
    @classmethod
    def validate_template(cls, value: str) -> str:
        NoteTemplateValidator.validate(value)
        return value

    @model_validator(mode="after")
    def validate_notes_root(self) -> AppSettings:
        if self.notes_root is not None and not self.notes_root.is_absolute():
            raise ValueError("notes root must be absolute")
        return self


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or local_data_root() / "settings.json"

    def load(self) -> AppSettings:
        if not self.path.exists():
            return AppSettings()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        version = data.get("schema_version", data.get("SchemaVersion", 1))
        if version != 1:
            raise ValueError(f"unsupported settings schema version: {version}")
        if "SchemaVersion" in data:
            legacy_names = {
                "SchemaVersion": "schema_version",
                "NotesRoot": "notes_root",
                "UiLanguage": "ui_language",
                "Hotkey": "hotkey",
                "OcrMode": "ocr_mode",
                "OcrBaseUrl": "ocr_base_url",
                "PpOcrV6Endpoint": "pp_ocr_v6_endpoint",
                "PaddleOcrVl16Endpoint": "paddle_ocr_vl16_endpoint",
                "OcrAuthScheme": "ocr_auth_scheme",
                "LlmProvider": "llm_provider",
                "LlmBaseUrl": "llm_base_url",
                "LlmModel": "llm_model",
                "LlmPrompt": "llm_prompt",
                "NoteTemplate": "note_template",
                "RequestTimeoutSeconds": "request_timeout_seconds",
                "MaxOcrCharactersForLlm": "max_ocr_characters_for_llm",
                "StartWithWindows": "start_with_windows",
            }
            data = {legacy_names.get(key, key): value for key, value in data.items()}
        for deprecated in ("llm_provider", "request_timeout_seconds", "start_with_windows"):
            data.pop(deprecated, None)
        return AppSettings.model_validate(data)

    def save(self, settings: AppSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
        payload = settings.model_dump(mode="json")
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)
