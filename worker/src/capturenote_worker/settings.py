from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .local_data import local_data_root
from .models import OcrMode
from .notes import DEFAULT_TEMPLATE, NoteTemplateValidator, migrate_legacy_template

DEFAULT_PROMPT = (
    "You turn OCR text from a message screenshot into a concise Chinese note sentence. "
    "Preserve decisions, factual claims, disagreements, and actionable items. "
    "Do not invent missing context or silently correct uncertain names. Return only "
    'the note body in Markdown; do not add a title or code fence. You must prepend "> " '
    "to the beginning of EVERY single line in your response."
)
DEFAULT_OCR_BASE_URL = "https://paddleocr.aistudio-app.com"
DEFAULT_OCR_ENDPOINT = "/api/v2/ocr/jobs"
DEFAULT_OCR_URL = f"{DEFAULT_OCR_BASE_URL}{DEFAULT_OCR_ENDPOINT}"


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: int = 1
    notes_root: Path | None = None
    ui_language: Literal["zh-CN", "en-US"] = "zh-CN"
    hotkey: str = "Ctrl+Shift+K"
    ocr_mode: OcrMode = OcrMode.PP_OCR_V6
    ocr_auth_scheme: Literal["Bearer", "token", "X-API-Key", "None"] = "Bearer"
    simple_ocr_url: str = DEFAULT_OCR_URL
    context_ocr_url: str = DEFAULT_OCR_URL
    context_ocr_mode: Literal["PaddleOcrVl16", "Custom"] = "PaddleOcrVl16"
    context_ocr_auth_scheme: Literal["Bearer", "token", "X-API-Key", "None"] = "Bearer"
    context_capture_delay_ms: int = Field(default=350, ge=0, le=5000)
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-v4-flash"
    llm_prompt: str = DEFAULT_PROMPT
    note_template: str = DEFAULT_TEMPLATE
    schedule_enabled: bool = True
    schedule_mode: Literal["Graph", "Custom"] = "Graph"
    graph_client_id: str = ""
    schedule_command_template: str = '["todo", "add", "{{message}}"]'
    max_ocr_characters_for_llm: int = Field(default=50_000, ge=100, le=2_000_000)

    @field_validator("llm_base_url", "simple_ocr_url", "context_ocr_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        value = value.rstrip("/")
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("must be an absolute HTTP(S) URL")
        return value

    @field_validator("ocr_mode")
    @classmethod
    def validate_selected_ocr_mode(cls, value: OcrMode) -> OcrMode:
        if value == OcrMode.PADDLE_OCR_VL_16:
            raise ValueError("selection OCR mode only supports PP-OCRv6 or Custom")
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

    @field_validator("schedule_command_template")
    @classmethod
    def validate_schedule_command(cls, value: str) -> str:
        try:
            raw_arguments: object = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError("schedule command must be a JSON array") from exc
        if not isinstance(raw_arguments, list):
            raise ValueError("schedule command must contain 1 to 32 arguments and {{message}}")
        raw_items = cast(list[object], raw_arguments)
        if not 1 <= len(raw_items) <= 32 or not all(
            isinstance(item, str) and item for item in raw_items
        ):
            raise ValueError("schedule command must contain 1 to 32 arguments and {{message}}")
        arguments = cast(list[str], raw_items)
        if not any("{{message}}" in item for item in arguments):
            raise ValueError("schedule command must contain 1 to 32 arguments and {{message}}")
        if any(
            "{{" in item.replace("{{message}}", "") or "}}" in item.replace("{{message}}", "")
            for item in arguments
        ):
            raise ValueError("schedule command only supports the {{message}} variable")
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
                "SimpleOcrUrl": "simple_ocr_url",
                "ContextOcrUrl": "context_ocr_url",
                "ContextOcrMode": "context_ocr_mode",
                "ContextOcrAuthScheme": "context_ocr_auth_scheme",
                "ContextCaptureDelayMs": "context_capture_delay_ms",
                "LlmProvider": "llm_provider",
                "LlmBaseUrl": "llm_base_url",
                "LlmModel": "llm_model",
                "LlmPrompt": "llm_prompt",
                "NoteTemplate": "note_template",
                "ScheduleEnabled": "schedule_enabled",
                "ScheduleMode": "schedule_mode",
                "GraphClientId": "graph_client_id",
                "GraphTenant": "graph_tenant",
                "ScheduleCommandTemplate": "schedule_command_template",
                "RequestTimeoutSeconds": "request_timeout_seconds",
                "MaxOcrCharactersForLlm": "max_ocr_characters_for_llm",
                "StartWithWindows": "start_with_windows",
            }
            data = {legacy_names.get(key, key): value for key, value in data.items()}
        for deprecated in (
            "graph_tenant",
            "llm_provider",
            "request_timeout_seconds",
            "start_with_windows",
        ):
            data.pop(deprecated, None)
        if data.get("ocr_mode") == OcrMode.PADDLE_OCR_VL_16:
            data["ocr_mode"] = OcrMode.PP_OCR_V6
        if "note_template" in data:
            migrated_template = migrate_legacy_template(str(data["note_template"]))
            data["note_template"] = (
                migrated_template if migrated_template.strip() else DEFAULT_TEMPLATE
            )
        base_url = str(data.pop("ocr_base_url", DEFAULT_OCR_BASE_URL)).rstrip("/")
        selected_endpoint = str(data.pop("pp_ocr_v6_endpoint", DEFAULT_OCR_ENDPOINT))
        context_endpoint = str(data.pop("paddle_ocr_vl16_endpoint", DEFAULT_OCR_ENDPOINT))
        if "simple_ocr_url" not in data:
            data["simple_ocr_url"] = f"{base_url}/{selected_endpoint.lstrip('/')}"
        if "context_ocr_url" not in data:
            data["context_ocr_url"] = f"{base_url}/{context_endpoint.lstrip('/')}"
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
