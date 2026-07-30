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
    assert settings.ocr_base_url == "https://paddleocr.aistudio-app.com"
    assert settings.ui_language == "zh-CN"
    assert settings.hotkey == "Ctrl+Shift+K"
    assert settings.pp_ocr_v6_endpoint == "/api/v2/ocr/jobs"
    assert settings.paddle_ocr_vl16_endpoint == "/api/v2/ocr/jobs"
    assert settings.llm_model == "deepseek-v4-flash"
    assert 'prepend "> "' in settings.llm_prompt
    assert settings.note_template.startswith("> [!NOTE] {{captured_at}}")

    store.save(settings)

    assert store.load() == settings
    raw = store.path.read_text(encoding="utf-8")
    assert "api_key" not in raw.lower()
    assert not list(store.path.parent.glob("*.tmp-*"))


def test_custom_ocr_mode_round_trips(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "CaptureNote" / "settings.json")
    settings = AppSettings(
        ocr_mode=OcrMode.CUSTOM,
        ocr_base_url="https://ocr.example.test",
        pp_ocr_v6_endpoint="/ocr",
        ocr_auth_scheme="X-API-Key",
    )

    store.save(settings)

    loaded = store.load()
    assert loaded.ocr_mode.value == "Custom"
    assert loaded.ocr_base_url == "https://ocr.example.test"
    assert loaded.pp_ocr_v6_endpoint == "/ocr"
    assert loaded.ocr_auth_scheme == "X-API-Key"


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
    assert {
        "llm_provider",
        "request_timeout_seconds",
        "start_with_windows",
    }.isdisjoint(settings.model_dump())
