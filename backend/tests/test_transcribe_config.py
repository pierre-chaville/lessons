"""Unit tests for the transcription configurations list (Preferences > Transcription)."""

import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

from app.config import DEFAULT_CONFIG, DEFAULT_TRANSCRIBE_PROMPT, normalize_config, select_transcribe_prompt

DEFAULT_ENTRY = {
    "name": "Default",
    "mode": "asr",
    "model": "nova-3",
    "audience_segment_prefix": "[audience]",
    "model_preset_id": None,
    "fallback_model_preset_id": None,
    "text": "",
    "hebrew_mode": "native",
    "skip_correction": True,
    "add_glossary_terms": True,
}


def test_defaults_to_one_asr_configuration() -> None:
    transcribe = normalize_config({})["transcribe"]
    assert transcribe == {"language": "fr", "prompts": [DEFAULT_ENTRY]}


def test_legacy_single_asr_configuration_is_migrated() -> None:
    transcribe = normalize_config(
        {"transcribe": {"model": "nova-2", "language": "en", "audience_segment_prefix": "[q]"}}
    )["transcribe"]
    assert transcribe == {
        "language": "en",
        "prompts": [{**DEFAULT_ENTRY, "model": "nova-2", "audience_segment_prefix": "[q]"}],
    }


def test_legacy_multimodal_configuration_is_migrated() -> None:
    transcribe = normalize_config(
        {
            "transcribe": {
                "mode": "multimodal",
                "model": "nova-3",
                "language": "fr",
                "multimodal": {
                    "model_preset_id": "4",
                    "prompt": "Transcris",
                    "hebrew_mode": "translit",
                    "skip_correction": False,
                    "add_glossary_terms": True,
                },
            }
        }
    )["transcribe"]
    assert set(transcribe) == {"language", "prompts"}
    assert transcribe["prompts"] == [
        {
            **DEFAULT_ENTRY,
            "mode": "multimodal",
            "model_preset_id": 4,
            "text": "Transcris",
            "hebrew_mode": "translit",
            "skip_correction": False,
        }
    ]


def test_configurations_are_normalized() -> None:
    prompts = normalize_config(
        {
            "transcribe": {
                "prompts": [
                    {"name": "Gemini", "mode": "multimodal", "model_preset_id": "7", "add_glossary_terms": "yes"},
                    {"name": "Bad", "mode": "whisper", "hebrew_mode": "klingon", "model": ""},
                    "not a dict",
                ]
            }
        }
    )["transcribe"]["prompts"]
    assert prompts == [
        {**DEFAULT_ENTRY, "name": "Gemini", "mode": "multimodal", "model_preset_id": 7},
        {**DEFAULT_ENTRY, "name": "Bad"},
    ]


def test_empty_list_falls_back_to_default_configuration() -> None:
    assert normalize_config({"transcribe": {"prompts": []}})["transcribe"]["prompts"] == [DEFAULT_ENTRY]


def test_select_transcribe_prompt_by_name_else_first() -> None:
    config = normalize_config(
        {"transcribe": {"prompts": [{"name": "Deepgram"}, {"name": "Gemini", "mode": "multimodal"}]}}
    )
    assert select_transcribe_prompt(config, "Gemini")["mode"] == "multimodal"
    assert select_transcribe_prompt(config, "Unknown")["name"] == "Deepgram"
    assert select_transcribe_prompt(config)["name"] == "Deepgram"
    # A legacy (not yet migrated) configuration still resolves.
    legacy = {"transcribe": {"mode": "multimodal", "multimodal": {"model_preset_id": 3}}}
    assert select_transcribe_prompt(legacy)["model_preset_id"] == 3


def test_defaults_are_not_mutated() -> None:
    normalize_config({"transcribe": {"prompts": [{"name": "X", "mode": "multimodal"}]}})
    assert DEFAULT_CONFIG["transcribe"]["prompts"] == [DEFAULT_TRANSCRIBE_PROMPT]
    assert DEFAULT_TRANSCRIBE_PROMPT["mode"] == "asr"
