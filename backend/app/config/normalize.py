"""Migration of former configuration formats and normalization of the values."""

from typing import Any, Dict
import copy

from app.config.defaults import (
    DEFAULT_BRIEF_MAX_TOKENS,
    DEFAULT_CONFIG,
    DEFAULT_CORRECTION_PROMPT_MAX_TOKENS,
    DEFAULT_EDITED_MIN_ALIGNMENT_SCORE,
    DEFAULT_EDITION_PROMPT_MAX_TOKENS,
    DEFAULT_EXTRACTION_PROMPT_MAX_TOKENS,
    DEFAULT_GLOSSARY_MAX_TOKENS,
    DEFAULT_GLOSSARY_PROMPT,
    DEFAULT_IDEAS_PROMPT_MAX_TOKENS,
    DEFAULT_RAG_CHUNK_MAX_CHARS,
    DEFAULT_RAG_CHUNK_TARGET_CHARS,
    DEFAULT_RAG_EMBEDDING_MODEL,
    DEFAULT_RAG_FULL_TEXT_SEARCH_K,
    DEFAULT_RAG_LLM_MODEL,
    DEFAULT_RAG_LLM_PROMPT,
    DEFAULT_RAG_RERANKING_MODEL,
    DEFAULT_RAG_RERANKING_TOP_N,
    DEFAULT_RAG_RETRIEVAL_K,
    DEFAULT_SOURCES_PROMPT_MAX_TOKENS,
    DEFAULT_SUMMARY_MIN_ALIGNMENT_SCORE,
    DEFAULT_SUMMARY_PROMPT_MAX_TOKENS,
    DEFAULT_TRANSCRIBE_PROMPT,
    LEGACY_TRANSCRIBE_KEYS,
    MIN_CORRECTION_PROMPT_MAX_TOKENS,
    MIN_EDITION_PROMPT_MAX_TOKENS,
    MIN_EXTRACTION_PROMPT_MAX_TOKENS,
    MIN_IDEAS_PROMPT_MAX_TOKENS,
    MIN_SOURCES_PROMPT_MAX_TOKENS,
    MIN_SUMMARY_PROMPT_MAX_TOKENS,
    MIN_SYNTHESIS_MAX_TOKENS,
    MIN_SYNTHESIS_TARGET_WORDS,
    TRANSCRIBE_MODES,
)
from app.schemas.common import HebrewMode


def _sanitize_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Remove sensitive keys before persisting configuration."""
    if not config:
        return {}
    cleaned = dict(config)
    cleaned.pop("api_key", None)
    return cleaned


def _migrate_legacy_brief_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Promote legacy summary.brief config to top-level brief config."""
    if not config:
        return {}

    migrated = dict(config)
    summary = migrated.get("summary")
    if isinstance(summary, dict):
        legacy_brief = summary.get("brief")
        if legacy_brief is not None:
            if "brief" not in migrated:
                migrated["brief"] = legacy_brief
            summary_copy = dict(summary)
            summary_copy.pop("brief", None)
            migrated["summary"] = summary_copy
    return migrated


def _migrate_summary_prompt_model_presets(config: Dict[str, Any]) -> Dict[str, Any]:
    """Move legacy summary model settings to prompt-level prompt settings."""
    if not config:
        return {}

    migrated = dict(config)
    summary = migrated.get("summary")
    if not isinstance(summary, dict):
        return migrated

    summary_copy = dict(summary)
    legacy_max_tokens = summary_copy.get("max_tokens")
    if legacy_max_tokens is None:
        legacy_max_length = summary_copy.get("max_length")
        try:
            legacy_max_tokens = int(legacy_max_length) * 4
        except (TypeError, ValueError):
            legacy_max_tokens = DEFAULT_SUMMARY_PROMPT_MAX_TOKENS
    prompts = summary_copy.get("prompts", [])
    if not prompts and summary_copy.get("prompt"):
        prompts = [{"name": "Default", "text": summary_copy.get("prompt")}]

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)
        prompt_copy.setdefault("model_preset_id", None)
        prompt_copy.setdefault("max_tokens", legacy_max_tokens)
        prompt_copy.setdefault("hebrew_mode", "translit")
        normalized_prompts.append(prompt_copy)
    if normalized_prompts:
        summary_copy["prompts"] = normalized_prompts

    # Remove legacy summary-level model tuning fields.
    for key in ("provider", "model", "temperature", "max_tokens", "prompt", "max_length"):
        summary_copy.pop(key, None)

    migrated["summary"] = summary_copy
    return migrated


def _migrate_correction_prompt_model_presets(config: Dict[str, Any]) -> Dict[str, Any]:
    """Move legacy correction model settings to prompt-level settings."""
    if not config:
        return {}

    migrated = dict(config)
    correction = migrated.get("correction")
    if not isinstance(correction, dict):
        return migrated

    correction_copy = dict(correction)
    legacy_max_tokens = correction_copy.get(
        "max_tokens", DEFAULT_CORRECTION_PROMPT_MAX_TOKENS
    )
    prompts = correction_copy.get("prompts", [])
    if not prompts and correction_copy.get("prompt"):
        prompts = [{"name": "Default", "text": correction_copy.get("prompt")}]

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)
        prompt_copy.setdefault("model_preset_id", None)
        prompt_copy.setdefault("max_tokens", legacy_max_tokens)
        prompt_copy.setdefault("hebrew_mode", "translit")
        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        correction_copy["prompts"] = normalized_prompts

    for key in ("provider", "model", "temperature", "max_tokens", "prompt"):
        correction_copy.pop(key, None)

    migrated["correction"] = correction_copy
    return migrated


def _normalize_summary_prompt_limits(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize per-prompt summary max_tokens to a safe integer minimum."""
    if not config:
        return {}

    normalized = dict(config)
    summary = normalized.get("summary")
    if not isinstance(summary, dict):
        return normalized

    summary_copy = dict(summary)
    prompts = summary_copy.get("prompts")
    if not isinstance(prompts, list):
        normalized["summary"] = summary_copy
        return normalized

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)
        raw_max_tokens = prompt_copy.get("max_tokens")
        if raw_max_tokens is None and "max_length" in prompt_copy:
            try:
                raw_max_tokens = int(prompt_copy.get("max_length")) * 4
            except (TypeError, ValueError):
                raw_max_tokens = DEFAULT_SUMMARY_PROMPT_MAX_TOKENS
        if raw_max_tokens is None:
            raw_max_tokens = DEFAULT_SUMMARY_PROMPT_MAX_TOKENS
        try:
            prompt_max_tokens = int(raw_max_tokens)
        except (TypeError, ValueError):
            prompt_max_tokens = DEFAULT_SUMMARY_PROMPT_MAX_TOKENS
        prompt_copy["max_tokens"] = max(MIN_SUMMARY_PROMPT_MAX_TOKENS, prompt_max_tokens)
        prompt_copy.pop("max_length", None)
        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        summary_copy["prompts"] = normalized_prompts
    normalized["summary"] = summary_copy
    return normalized


def _normalize_correction_prompt_limits(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize correction prompt-level max_tokens and model_preset_id."""
    if not config:
        return {}

    normalized = dict(config)
    correction = normalized.get("correction")
    if not isinstance(correction, dict):
        return normalized

    correction_copy = dict(correction)
    prompts = correction_copy.get("prompts")
    if not isinstance(prompts, list):
        normalized["correction"] = correction_copy
        return normalized

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)

        raw_max_tokens = prompt_copy.get(
            "max_tokens", DEFAULT_CORRECTION_PROMPT_MAX_TOKENS
        )
        try:
            prompt_max_tokens = int(raw_max_tokens)
        except (TypeError, ValueError):
            prompt_max_tokens = DEFAULT_CORRECTION_PROMPT_MAX_TOKENS
        prompt_copy["max_tokens"] = max(
            MIN_CORRECTION_PROMPT_MAX_TOKENS, prompt_max_tokens
        )

        raw_model_preset_id = prompt_copy.get("model_preset_id")
        if raw_model_preset_id in (None, ""):
            prompt_copy["model_preset_id"] = None
        else:
            try:
                prompt_copy["model_preset_id"] = int(raw_model_preset_id)
            except (TypeError, ValueError):
                prompt_copy["model_preset_id"] = None

        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        correction_copy["prompts"] = normalized_prompts
    normalized["correction"] = correction_copy
    return normalized


def _normalize_brief_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize brief config to model_preset_id/max_tokens/prompt shape."""
    if not config:
        return {}

    normalized = dict(config)
    brief = normalized.get("brief")
    if not isinstance(brief, dict):
        normalized["brief"] = dict(DEFAULT_CONFIG["brief"])
        return normalized

    brief_copy = dict(brief)
    prompt = brief_copy.get("prompt")
    if not isinstance(prompt, str):
        prompt = DEFAULT_CONFIG["brief"]["prompt"]
    brief_copy["prompt"] = prompt

    raw_model_preset_id = brief_copy.get("model_preset_id")
    if raw_model_preset_id in (None, ""):
        brief_copy["model_preset_id"] = None
    else:
        try:
            brief_copy["model_preset_id"] = int(raw_model_preset_id)
        except (TypeError, ValueError):
            brief_copy["model_preset_id"] = None

    raw_max_tokens = brief_copy.get("max_tokens", DEFAULT_BRIEF_MAX_TOKENS)
    try:
        max_tokens = int(raw_max_tokens)
    except (TypeError, ValueError):
        max_tokens = DEFAULT_BRIEF_MAX_TOKENS
    brief_copy["max_tokens"] = max(1, max_tokens)

    # Remove legacy LLMConfig fields from brief.
    for key in ("provider", "model", "temperature"):
        brief_copy.pop(key, None)

    normalized["brief"] = brief_copy
    return normalized


def _normalize_glossary_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize glossary completion config to model_preset_id/max_tokens/prompt shape."""
    if not config:
        return {}

    normalized = dict(config)
    glossary = normalized.get("glossary")
    if not isinstance(glossary, dict):
        normalized["glossary"] = dict(DEFAULT_CONFIG["glossary"])
        return normalized

    glossary_copy = dict(glossary)
    prompt = glossary_copy.get("prompt")
    if not isinstance(prompt, str):
        prompt = DEFAULT_GLOSSARY_PROMPT
    glossary_copy["prompt"] = prompt

    raw_model_preset_id = glossary_copy.get("model_preset_id")
    if raw_model_preset_id in (None, ""):
        glossary_copy["model_preset_id"] = None
    else:
        try:
            glossary_copy["model_preset_id"] = int(raw_model_preset_id)
        except (TypeError, ValueError):
            glossary_copy["model_preset_id"] = None

    try:
        max_tokens = int(glossary_copy.get("max_tokens", DEFAULT_GLOSSARY_MAX_TOKENS))
    except (TypeError, ValueError):
        max_tokens = DEFAULT_GLOSSARY_MAX_TOKENS
    glossary_copy["max_tokens"] = max(1, max_tokens)

    normalized["glossary"] = glossary_copy
    return normalized


def _migrate_edition_prompt_model_presets(config: Dict[str, Any]) -> Dict[str, Any]:
    """Move legacy edition model settings to prompt-level settings."""
    if not config:
        return {}

    migrated = dict(config)
    edition = migrated.get("edition")
    if not isinstance(edition, dict):
        return migrated

    edition_copy = dict(edition)
    legacy_max_tokens = edition_copy.get(
        "max_tokens", DEFAULT_EDITION_PROMPT_MAX_TOKENS
    )
    prompts = edition_copy.get("prompts", [])
    if not prompts and edition_copy.get("prompt"):
        prompts = [{"name": "Default", "text": edition_copy.get("prompt")}]

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)
        prompt_copy.setdefault("model_preset_id", None)
        prompt_copy.setdefault("max_tokens", legacy_max_tokens)
        prompt_copy.setdefault("hebrew_mode", "translit")
        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        edition_copy["prompts"] = normalized_prompts

    for key in ("provider", "model", "temperature", "max_tokens", "prompt"):
        edition_copy.pop(key, None)

    migrated["edition"] = edition_copy
    return migrated


def _normalize_edition_prompt_limits(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize edition prompt-level max_tokens and model_preset_id."""
    if not config:
        return {}

    normalized = dict(config)
    edition = normalized.get("edition")
    if not isinstance(edition, dict):
        return normalized

    edition_copy = dict(edition)
    prompts = edition_copy.get("prompts")
    if not isinstance(prompts, list):
        normalized["edition"] = edition_copy
        return normalized

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)

        raw_max_tokens = prompt_copy.get(
            "max_tokens", DEFAULT_EDITION_PROMPT_MAX_TOKENS
        )
        try:
            prompt_max_tokens = int(raw_max_tokens)
        except (TypeError, ValueError):
            prompt_max_tokens = DEFAULT_EDITION_PROMPT_MAX_TOKENS
        prompt_copy["max_tokens"] = max(MIN_EDITION_PROMPT_MAX_TOKENS, prompt_max_tokens)

        raw_model_preset_id = prompt_copy.get("model_preset_id")
        if raw_model_preset_id in (None, ""):
            prompt_copy["model_preset_id"] = None
        else:
            try:
                prompt_copy["model_preset_id"] = int(raw_model_preset_id)
            except (TypeError, ValueError):
                prompt_copy["model_preset_id"] = None

        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        edition_copy["prompts"] = normalized_prompts
    normalized["edition"] = edition_copy
    return normalized


def _migrate_extraction_prompt_model_presets(config: Dict[str, Any]) -> Dict[str, Any]:
    """Move legacy extraction model settings to prompt-level settings."""
    if not config:
        return {}

    migrated = dict(config)
    extraction = migrated.get("extraction")
    if not isinstance(extraction, dict):
        return migrated

    extraction_copy = dict(extraction)
    legacy_max_tokens = extraction_copy.get(
        "max_tokens", DEFAULT_EXTRACTION_PROMPT_MAX_TOKENS
    )
    prompts = extraction_copy.get("prompts", [])
    if not prompts and extraction_copy.get("prompt"):
        prompts = [{"name": "Default", "text": extraction_copy.get("prompt")}]

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)
        prompt_copy.setdefault("model_preset_id", None)
        prompt_copy.setdefault("max_tokens", legacy_max_tokens)
        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        extraction_copy["prompts"] = normalized_prompts

    for key in ("provider", "model", "temperature", "max_tokens", "prompt"):
        extraction_copy.pop(key, None)

    migrated["extraction"] = extraction_copy
    return migrated


def _normalize_extraction_prompt_limits(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize extraction prompt-level max_tokens and model_preset_id."""
    if not config:
        return {}

    normalized = dict(config)
    extraction = normalized.get("extraction")
    if not isinstance(extraction, dict):
        return normalized

    extraction_copy = dict(extraction)
    prompts = extraction_copy.get("prompts")
    if not isinstance(prompts, list):
        normalized["extraction"] = extraction_copy
        return normalized

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)
        raw_max_tokens = prompt_copy.get(
            "max_tokens", DEFAULT_EXTRACTION_PROMPT_MAX_TOKENS
        )
        try:
            prompt_max_tokens = int(raw_max_tokens)
        except (TypeError, ValueError):
            prompt_max_tokens = DEFAULT_EXTRACTION_PROMPT_MAX_TOKENS
        prompt_copy["max_tokens"] = max(MIN_EXTRACTION_PROMPT_MAX_TOKENS, prompt_max_tokens)

        raw_model_preset_id = prompt_copy.get("model_preset_id")
        if raw_model_preset_id in (None, ""):
            prompt_copy["model_preset_id"] = None
        else:
            try:
                prompt_copy["model_preset_id"] = int(raw_model_preset_id)
            except (TypeError, ValueError):
                prompt_copy["model_preset_id"] = None

        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        extraction_copy["prompts"] = normalized_prompts
    normalized["extraction"] = extraction_copy
    return normalized


def _migrate_sources_prompt_model_presets(config: Dict[str, Any]) -> Dict[str, Any]:
    """Move legacy sources model settings to prompt-level settings."""
    if not config:
        return {}

    migrated = dict(config)
    sources = migrated.get("sources")
    if not isinstance(sources, dict):
        return migrated

    sources_copy = dict(sources)
    legacy_max_tokens = sources_copy.get(
        "max_tokens", DEFAULT_SOURCES_PROMPT_MAX_TOKENS
    )
    prompts = sources_copy.get("prompts", [])
    if not prompts and sources_copy.get("prompt"):
        prompts = [{"name": "Default", "text": sources_copy.get("prompt")}]

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)
        prompt_copy.setdefault("model_preset_id", None)
        prompt_copy.setdefault("max_tokens", legacy_max_tokens)
        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        sources_copy["prompts"] = normalized_prompts

    for key in ("provider", "model", "temperature", "max_tokens", "prompt"):
        sources_copy.pop(key, None)

    migrated["sources"] = sources_copy
    return migrated


def _normalize_alignment_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize alignment score thresholds to [0.0, 1.0]."""
    if not config:
        return {}

    normalized = dict(config)
    alignment = normalized.get("alignment")
    if not isinstance(alignment, dict):
        normalized["alignment"] = dict(DEFAULT_CONFIG["alignment"])
        return normalized

    alignment_copy = dict(alignment)

    def _score(raw: Any, default: float) -> float:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = default
        return max(0.0, min(1.0, value))

    alignment_copy["edited_min_score"] = _score(
        alignment_copy.get("edited_min_score", DEFAULT_EDITED_MIN_ALIGNMENT_SCORE),
        DEFAULT_EDITED_MIN_ALIGNMENT_SCORE,
    )
    alignment_copy["summary_min_score"] = _score(
        alignment_copy.get("summary_min_score", DEFAULT_SUMMARY_MIN_ALIGNMENT_SCORE),
        DEFAULT_SUMMARY_MIN_ALIGNMENT_SCORE,
    )

    normalized["alignment"] = alignment_copy
    return normalized


def _migrate_transcribe_prompts(config: Dict[str, Any]) -> Dict[str, Any]:
    """Turn the former single transcription configuration into a one-entry list."""
    if not config:
        return {}
    transcribe = config.get("transcribe")
    if not isinstance(transcribe, dict):
        return config
    transcribe_copy = dict(transcribe)
    has_legacy = any(key in transcribe_copy for key in LEGACY_TRANSCRIBE_KEYS)
    if not isinstance(transcribe_copy.get("prompts"), list) and has_legacy:
        multimodal = transcribe_copy.get("multimodal")
        multimodal = multimodal if isinstance(multimodal, dict) else {}
        entry = dict(DEFAULT_TRANSCRIBE_PROMPT)
        entry.update(
            {
                "mode": transcribe_copy.get("mode", entry["mode"]),
                "model": transcribe_copy.get("model", entry["model"]),
                "audience_segment_prefix": transcribe_copy.get("audience_segment_prefix")
                or transcribe_copy.get("removed_audience_segment_text")
                or entry["audience_segment_prefix"],
                "model_preset_id": multimodal.get("model_preset_id"),
                "text": multimodal.get("prompt", ""),
                "hebrew_mode": multimodal.get("hebrew_mode", entry["hebrew_mode"]),
                "skip_correction": multimodal.get("skip_correction", entry["skip_correction"]),
                "add_glossary_terms": multimodal.get("add_glossary_terms", entry["add_glossary_terms"]),
            }
        )
        transcribe_copy["prompts"] = [entry]
    for key in LEGACY_TRANSCRIBE_KEYS:
        transcribe_copy.pop(key, None)
    migrated = dict(config)
    migrated["transcribe"] = transcribe_copy
    return migrated


def _normalize_transcribe_prompt(prompt: Dict[str, Any]) -> Dict[str, Any]:
    entry = dict(prompt)
    defaults = DEFAULT_TRANSCRIBE_PROMPT
    if not isinstance(entry.get("name"), str):
        entry["name"] = ""
    if entry.get("mode") not in TRANSCRIBE_MODES:
        entry["mode"] = defaults["mode"]
    for key in ("model", "audience_segment_prefix"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            entry[key] = defaults[key]
    if not isinstance(entry.get("text"), str):
        entry["text"] = defaults["text"]
    for key in ("model_preset_id", "fallback_model_preset_id"):
        raw_preset_id = entry.get(key)
        if raw_preset_id in (None, ""):
            entry[key] = None
        else:
            try:
                entry[key] = int(raw_preset_id)
            except (TypeError, ValueError):
                entry[key] = None
    if entry.get("hebrew_mode") not in {mode.value for mode in HebrewMode}:
        entry["hebrew_mode"] = defaults["hebrew_mode"]
    for flag in ("skip_correction", "add_glossary_terms"):
        if not isinstance(entry.get(flag), bool):
            entry[flag] = defaults[flag]
    return entry


def _normalize_transcribe_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize the global transcription language and the list of transcription configurations."""
    if not config:
        return {}

    normalized = _migrate_transcribe_prompts(config)
    transcribe = normalized.get("transcribe")
    if not isinstance(transcribe, dict):
        normalized["transcribe"] = copy.deepcopy(DEFAULT_CONFIG["transcribe"])
        return normalized

    transcribe_copy = dict(transcribe)
    language = transcribe_copy.get("language")
    transcribe_copy["language"] = language.strip() if isinstance(language, str) and language.strip() else "fr"
    prompts = transcribe_copy.get("prompts")
    entries = [
        _normalize_transcribe_prompt(prompt)
        for prompt in (prompts if isinstance(prompts, list) else [])
        if isinstance(prompt, dict)
    ]
    transcribe_copy["prompts"] = entries or [dict(DEFAULT_TRANSCRIBE_PROMPT)]
    normalized["transcribe"] = transcribe_copy
    return normalized


def select_transcribe_prompt(config: Dict[str, Any], prompt_type: str | None = None) -> Dict[str, Any]:
    """The transcription configuration named ``prompt_type``, else the first one."""
    prompts = (_normalize_transcribe_config(config or {"transcribe": {}}).get("transcribe") or {}).get("prompts") or []
    if prompt_type:
        for prompt in prompts:
            if prompt.get("name") == prompt_type:
                return prompt
    return prompts[0] if prompts else dict(DEFAULT_TRANSCRIBE_PROMPT)


def _normalize_ideas_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize the idea types and the idea extraction prompts."""
    if not config:
        return {}

    normalized = dict(config)
    defaults = DEFAULT_CONFIG["ideas"]
    ideas = normalized.get("ideas")
    if not isinstance(ideas, dict):
        normalized["ideas"] = copy.deepcopy(defaults)
        return normalized

    idea_types = []
    seen_names: set[str] = set()
    raw_types = ideas.get("idea_types")
    for raw in raw_types if isinstance(raw_types, list) else []:
        if not isinstance(raw, dict):
            continue
        entry = {
            key: str(raw.get(key) or "").strip() for key in ("name", "description", "summary_size")
        }
        if entry["name"] and entry["name"] not in seen_names:
            seen_names.add(entry["name"])
            idea_types.append(entry)

    prompts = []
    raw_prompts = ideas.get("prompts")
    for raw in raw_prompts if isinstance(raw_prompts, list) else []:
        if not isinstance(raw, dict):
            continue
        prompt = dict(raw)
        try:
            max_tokens = int(prompt.get("max_tokens", DEFAULT_IDEAS_PROMPT_MAX_TOKENS))
        except (TypeError, ValueError):
            max_tokens = DEFAULT_IDEAS_PROMPT_MAX_TOKENS
        prompt["max_tokens"] = max(MIN_IDEAS_PROMPT_MAX_TOKENS, max_tokens)
        try:
            prompt["model_preset_id"] = int(prompt["model_preset_id"])
        except (KeyError, TypeError, ValueError):
            prompt["model_preset_id"] = None
        prompts.append(prompt)

    normalized["ideas"] = {
        **ideas,
        "idea_types": idea_types or copy.deepcopy(defaults["idea_types"]),
        "prompts": prompts or copy.deepcopy(defaults["prompts"]),
    }
    return normalized


def _int_or_default(value: Any, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return default


def _normalize_synthesis_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize the target length and the steps (prompt, model) of the booklet synthesis."""
    if not config:
        return {}

    defaults = DEFAULT_CONFIG["synthesis"]
    raw = config.get("synthesis")
    raw = raw if isinstance(raw, dict) else {}
    synthesis: Dict[str, Any] = {
        "target_words": _int_or_default(
            raw.get("target_words"), defaults["target_words"], MIN_SYNTHESIS_TARGET_WORDS
        )
    }
    for step in ("grouping", "plan", "writing"):
        raw_step = raw.get(step)
        raw_step = raw_step if isinstance(raw_step, dict) else {}
        try:
            preset_id = int(raw_step["model_preset_id"])
        except (KeyError, TypeError, ValueError):
            preset_id = None
        prompt = str(raw_step.get("prompt") or "")
        synthesis[step] = {
            "prompt": prompt if prompt.strip() else defaults[step]["prompt"],
            "model_preset_id": preset_id,
            "max_tokens": _int_or_default(
                raw_step.get("max_tokens"), defaults[step]["max_tokens"], MIN_SYNTHESIS_MAX_TOKENS
            ),
        }
    return {**config, "synthesis": synthesis}


def _normalize_rag_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize RAG search tuning settings."""
    if not config:
        return {}

    normalized = dict(config)
    rag = normalized.get("rag")
    if not isinstance(rag, dict):
        normalized["rag"] = dict(DEFAULT_CONFIG["rag"])
        return normalized

    rag_copy = dict(rag)

    def _positive_int(raw: Any, default: int) -> int:
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = default
        return max(1, value)

    chunk_target_chars = _positive_int(
        rag_copy.get("chunk_target_chars", DEFAULT_RAG_CHUNK_TARGET_CHARS),
        DEFAULT_RAG_CHUNK_TARGET_CHARS,
    )
    chunk_max_chars = _positive_int(
        rag_copy.get("chunk_max_chars", DEFAULT_RAG_CHUNK_MAX_CHARS),
        DEFAULT_RAG_CHUNK_MAX_CHARS,
    )
    rag_copy["chunk_target_chars"] = chunk_target_chars
    rag_copy["chunk_max_chars"] = max(chunk_target_chars, chunk_max_chars)

    retrieval_k = _positive_int(
        rag_copy.get("retrieval_k", DEFAULT_RAG_RETRIEVAL_K),
        DEFAULT_RAG_RETRIEVAL_K,
    )
    full_text_search_k = _positive_int(
        rag_copy.get("full_text_search_k", DEFAULT_RAG_FULL_TEXT_SEARCH_K),
        DEFAULT_RAG_FULL_TEXT_SEARCH_K,
    )
    reranking_top_n = _positive_int(
        rag_copy.get("reranking_top_n", DEFAULT_RAG_RERANKING_TOP_N),
        DEFAULT_RAG_RERANKING_TOP_N,
    )
    rag_copy["retrieval_k"] = retrieval_k
    rag_copy["full_text_search_k"] = full_text_search_k
    rag_copy["reranking_top_n"] = min(
        retrieval_k + full_text_search_k,
        reranking_top_n,
    )

    for key, default in (
        ("embedding_model", DEFAULT_RAG_EMBEDDING_MODEL),
        ("reranking_model", DEFAULT_RAG_RERANKING_MODEL),
        ("llm_model", DEFAULT_RAG_LLM_MODEL),
        ("llm_prompt", DEFAULT_RAG_LLM_PROMPT),
    ):
        value = rag_copy.get(key)
        rag_copy[key] = value.strip() if isinstance(value, str) and value.strip() else default

    normalized["rag"] = rag_copy
    return normalized


def _normalize_sources_prompt_limits(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize sources prompt-level max_tokens and model_preset_id."""
    if not config:
        return {}

    normalized = dict(config)
    sources = normalized.get("sources")
    if not isinstance(sources, dict):
        return normalized

    sources_copy = dict(sources)
    prompts = sources_copy.get("prompts")
    if not isinstance(prompts, list):
        normalized["sources"] = sources_copy
        return normalized

    normalized_prompts = []
    for prompt in prompts:
        if not isinstance(prompt, dict):
            continue
        prompt_copy = dict(prompt)
        raw_max_tokens = prompt_copy.get(
            "max_tokens", DEFAULT_SOURCES_PROMPT_MAX_TOKENS
        )
        try:
            prompt_max_tokens = int(raw_max_tokens)
        except (TypeError, ValueError):
            prompt_max_tokens = DEFAULT_SOURCES_PROMPT_MAX_TOKENS
        prompt_copy["max_tokens"] = max(MIN_SOURCES_PROMPT_MAX_TOKENS, prompt_max_tokens)

        raw_model_preset_id = prompt_copy.get("model_preset_id")
        if raw_model_preset_id in (None, ""):
            prompt_copy["model_preset_id"] = None
        else:
            try:
                prompt_copy["model_preset_id"] = int(raw_model_preset_id)
            except (TypeError, ValueError):
                prompt_copy["model_preset_id"] = None

        normalized_prompts.append(prompt_copy)

    if normalized_prompts:
        sources_copy["prompts"] = normalized_prompts
    normalized["sources"] = sources_copy
    return normalized


def merge_dicts(default: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge two dictionaries, with override taking precedence"""
    result = default.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


def normalize_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize, migrate, and sanitize a full configuration snapshot."""
    config = _sanitize_config(config or {})
    config = _migrate_legacy_brief_config(config)
    config = _migrate_summary_prompt_model_presets(config)
    config = _migrate_correction_prompt_model_presets(config)
    config = _migrate_edition_prompt_model_presets(config)
    config = _migrate_extraction_prompt_model_presets(config)
    config = _migrate_sources_prompt_model_presets(config)
    config = _migrate_transcribe_prompts(config)
    normalized = merge_dicts(copy.deepcopy(DEFAULT_CONFIG), config)
    normalized = _normalize_summary_prompt_limits(normalized)
    normalized = _normalize_correction_prompt_limits(normalized)
    normalized = _normalize_edition_prompt_limits(normalized)
    normalized = _normalize_extraction_prompt_limits(normalized)
    normalized = _normalize_sources_prompt_limits(normalized)
    normalized = _normalize_brief_config(normalized)
    normalized = _normalize_glossary_config(normalized)
    normalized = _normalize_transcribe_config(normalized)
    normalized = _normalize_alignment_config(normalized)
    normalized = _normalize_rag_config(normalized)
    normalized = _normalize_ideas_config(normalized)
    normalized = _normalize_synthesis_config(normalized)
    return _sanitize_config(normalized)
