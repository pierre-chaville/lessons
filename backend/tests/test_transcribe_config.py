"""Unit tests for transcription mode configuration (asr | multimodal)."""

import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

from config import DEFAULT_CONFIG, normalize_config


def test_defaults_to_asr_with_multimodal_defaults() -> None:
    transcribe = normalize_config({})["transcribe"]
    assert transcribe["mode"] == "asr"
    assert transcribe["model"] == "nova-3"
    assert transcribe["multimodal"] == {
        "model_preset_id": None,
        "prompt": "",
        "hebrew_mode": "native",
        "skip_correction": True,
        "add_glossary_terms": True,
    }


def test_legacy_transcribe_config_keeps_asr_settings() -> None:
    transcribe = normalize_config({"transcribe": {"model": "nova-2", "language": "en"}})["transcribe"]
    assert transcribe["mode"] == "asr"
    assert transcribe["model"] == "nova-2"
    assert transcribe["language"] == "en"
    assert transcribe["multimodal"]["skip_correction"] is True


def test_multimodal_settings_are_normalized() -> None:
    transcribe = normalize_config(
        {
            "transcribe": {
                "mode": "multimodal",
                "multimodal": {
                    "model_preset_id": "4",
                    "prompt": "Transcris",
                    "hebrew_mode": "translit",
                    "skip_correction": False,
                    "add_glossary_terms": "yes",
                },
            }
        }
    )["transcribe"]
    assert transcribe["mode"] == "multimodal"
    assert transcribe["multimodal"] == {
        "model_preset_id": 4,
        "prompt": "Transcris",
        "hebrew_mode": "translit",
        "skip_correction": False,
        "add_glossary_terms": True,  # invalid value falls back to the default
    }


def test_invalid_multimodal_hebrew_mode_falls_back_to_native() -> None:
    config = normalize_config({"transcribe": {"multimodal": {"hebrew_mode": "klingon"}}})
    assert config["transcribe"]["multimodal"]["hebrew_mode"] == "native"


def test_unknown_mode_falls_back_to_asr() -> None:
    assert normalize_config({"transcribe": {"mode": "whisper"}})["transcribe"]["mode"] == "asr"
    # The defaults themselves are not mutated by normalization.
    assert DEFAULT_CONFIG["transcribe"]["multimodal"]["model_preset_id"] is None
