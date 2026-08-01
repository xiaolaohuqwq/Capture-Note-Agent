from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from capturenote_worker.models import OcrMode
from capturenote_worker.settings import AppSettings, SettingsStore


def test_defaults_and_atomic_round_trip(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "CaptureNote" / "settings.json")
    defaults = AppSettings()
    settings = AppSettings(notes_root=(tmp_path / "笔记").resolve())

    assert defaults.notes_root is None
    assert settings.ui_language == "zh-CN"
    assert settings.hotkey == "Ctrl+Shift+K"
    assert settings.simple_ocr_url.endswith("/api/v2/ocr/jobs")
    assert settings.context_ocr_url.endswith("/api/v2/ocr/jobs")
    assert settings.context_ocr_mode == "PaddleOcrVl16"
    assert settings.context_ocr_auth_scheme == "Bearer"
    assert settings.context_capture_delay_ms == 350
    assert settings.schedule_enabled is True
    assert settings.schedule_mode == "Graph"
    assert settings.graph_client_id == ""
    assert "{{message}}" in settings.schedule_command_template
    assert settings.max_ocr_characters_for_llm == 50_000
    assert settings.llm_model == "deepseek-v4-flash"
    assert 'prepend "> "' in settings.llm_prompt
    assert settings.note_template == (
        "> [!NOTE] {{favicon}} {{captured_at}}\n"
        "{{summary}}\n"
        "> [shot]({{screenshot_file}}) [text]({{text_file}})\n"
    )

    store.save(settings)

    assert store.load() == settings
    raw = store.path.read_text(encoding="utf-8")
    assert "api_key" not in raw.lower()
    assert "ocr_base_url" not in raw
    assert "pp_ocr_v6_endpoint" not in raw
    assert "paddle_ocr_vl16_endpoint" not in raw
    assert not list(store.path.parent.glob("*.tmp-*"))


def test_custom_ocr_mode_round_trips(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "CaptureNote" / "settings.json")
    settings = AppSettings(
        ocr_mode=OcrMode.CUSTOM,
        simple_ocr_url="https://ocr.example.test/ocr",
        ocr_auth_scheme="X-API-Key",
        context_ocr_mode="Custom",
        context_ocr_auth_scheme="token",
    )

    store.save(settings)

    loaded = store.load()
    assert loaded.ocr_mode.value == "Custom"
    assert loaded.simple_ocr_url == "https://ocr.example.test/ocr"
    assert loaded.ocr_auth_scheme == "X-API-Key"
    assert loaded.context_ocr_mode == "Custom"
    assert loaded.context_ocr_auth_scheme == "token"


def test_invalid_url_template_and_schema_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        AppSettings(llm_base_url="api.example.test")
    with pytest.raises(ValidationError):
        AppSettings(note_template="{{unknown}}")
    with pytest.raises(ValidationError):
        AppSettings(hotkey="Ctrl")
    with pytest.raises(ValidationError):
        AppSettings(hotkey="Ctrl+Ctrl+S")
    with pytest.raises(ValidationError):
        AppSettings.model_validate({"ui_language": "fr-FR"})
    with pytest.raises(ValidationError):
        AppSettings(ocr_mode=OcrMode.PADDLE_OCR_VL_16)

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        SettingsStore(path).load()


def test_pascal_case_schema_one_settings_are_migrated(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "SchemaVersion": 1,
                "Hotkey": "Ctrl+Shift+K",
                "LlmBaseUrl": "https://provider.test/v1",
                "LlmModel": "custom-model",
                "LlmProvider": "DeepSeek",
                "RequestTimeoutSeconds": 120,
                "StartWithWindows": True,
            }
        ),
        encoding="utf-8",
    )

    settings = SettingsStore(path).load()

    assert settings.hotkey == "Ctrl+Shift+K"
    assert settings.llm_base_url == "https://provider.test/v1"
    assert settings.simple_ocr_url == "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
    assert settings.context_ocr_url == "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
    assert {
        "graph_tenant",
        "llm_provider",
        "request_timeout_seconds",
        "start_with_windows",
    }.isdisjoint(settings.model_dump())


def test_removed_selection_model_and_graph_tenant_are_migrated(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "ocr_mode": "PaddleOcrVl16",
                "context_ocr_mode": "Custom",
                "graph_tenant": "organizations",
            }
        ),
        encoding="utf-8",
    )

    settings = SettingsStore(path).load()

    assert settings.ocr_mode == OcrMode.PP_OCR_V6
    assert settings.context_ocr_mode == "Custom"
    assert "graph_tenant" not in settings.model_dump()


def test_legacy_split_ocr_urls_are_migrated_and_not_resaved(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "ocr_base_url": "https://ocr.example.test",
                "pp_ocr_v6_endpoint": "/selected",
                "paddle_ocr_vl16_endpoint": "/context",
            }
        ),
        encoding="utf-8",
    )

    store = SettingsStore(path)
    settings = store.load()
    store.save(settings)

    assert settings.simple_ocr_url == "https://ocr.example.test/selected"
    assert settings.context_ocr_url == "https://ocr.example.test/context"
    assert "ocr_base_url" not in path.read_text(encoding="utf-8")


def test_removed_template_variables_are_migrated(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "note_template": (
                    "{{summary}}|{{context_screenshot_file}}|{{favicon_file}}|"
                    "{{chat_name}}|{{schedule_action_status}}"
                ),
            }
        ),
        encoding="utf-8",
    )

    settings = SettingsStore(path).load()

    assert settings.note_template == "{{summary}}|{{screenshot_fullfile}}|{{favicon}}||"

    path.write_text(
        json.dumps({"schema_version": 1, "note_template": "{{scene_type}}"}),
        encoding="utf-8",
    )

    assert SettingsStore(path).load().note_template == AppSettings().note_template
