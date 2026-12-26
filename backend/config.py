"""Configuration management for the application"""

from pathlib import Path
from typing import Dict, Any
import copy
import json
import yaml
from sqlmodel import Session
from dotenv import load_dotenv, find_dotenv

from database import engine, create_db_and_tables
from models import AppConfig
from schemas.common import HebrewMode

CONFIG_FILE = Path(__file__).parent / "data/config.yaml"
CONFIG_RECORD_ID = 1
MIN_SUMMARY_PROMPT_MAX_TOKENS = 1
DEFAULT_SUMMARY_PROMPT_MAX_TOKENS = 1200
DEFAULT_BRIEF_MAX_TOKENS = 1000
DEFAULT_GLOSSARY_MAX_TOKENS = 8000
DEFAULT_GLOSSARY_PROMPT = """You complete entries of a glossary of Hebrew words, expressions, quotations and names found in French-language Torah lessons.

For each entry you receive its id, its Hebrew form (with niqqud) and, when available, the passage of the lesson where it was found. Return one result per entry, with the same id:

- translit: the transliteration used in the lessons, following French spelling conventions (e.g. תְּשׁוּבָה -> techouva, חֶסֶד -> 'hessed, שַׁבָּת -> chabbat).
- aliases: other common transliterations of the same Hebrew form (may be empty).
- type: term, expression, quotation, proper_name, book, author, holiday or place.
- translation: a short French translation or explanation.
- sefaria_title / sefaria_ref: for books, authors and quotations, the Sefaria title and reference (e.g. "Pirkei Avot", "Pirkei Avot 1:2"); leave empty otherwise or when unsure.

Use the context passage to choose the meaning that fits the lesson. Do not invent Sefaria references.
"""
TRANSCRIBE_MODES = ("asr", "multimodal")
DEFAULT_TRANSCRIBE_MODE = "asr"
# One transcription configuration of the Preferences › Transcription list. A task
# picks one by name (``prompt_type``), like the summary/edition prompts. ``text``
# is the multimodal prompt (empty: built-in default prompt).
DEFAULT_TRANSCRIBE_PROMPT: Dict[str, Any] = {
    "name": "Default",
    "mode": DEFAULT_TRANSCRIBE_MODE,
    "model": "nova-3",
    "audience_segment_prefix": "[audience]",
    "model_preset_id": None,
    # Multimodal: preset used for chunks the main model refuses (content moderation).
    "fallback_model_preset_id": None,
    "text": "",
    "hebrew_mode": HebrewMode.NATIVE.value,
    "skip_correction": True,
    "add_glossary_terms": True,
}
# Keys of the former single transcription configuration, moved into the list.
LEGACY_TRANSCRIBE_KEYS = ("mode", "model", "audience_segment_prefix", "removed_audience_segment_text", "multimodal")
DEFAULT_EDITION_PROMPT_MAX_TOKENS = 16000
MIN_EDITION_PROMPT_MAX_TOKENS = 256
DEFAULT_CORRECTION_PROMPT_MAX_TOKENS = 16000
MIN_CORRECTION_PROMPT_MAX_TOKENS = 256
DEFAULT_EXTRACTION_PROMPT_MAX_TOKENS = 4000
MIN_EXTRACTION_PROMPT_MAX_TOKENS = 256
DEFAULT_SOURCES_PROMPT_MAX_TOKENS = 4000
MIN_SOURCES_PROMPT_MAX_TOKENS = 256
DEFAULT_SYNTHESIS_TARGET_WORDS = 15000
MIN_SYNTHESIS_TARGET_WORDS = 500
MIN_SYNTHESIS_MAX_TOKENS = 256
DEFAULT_SYNTHESIS_GROUPING_PROMPT = """Vous êtes un expert en structuration thématique de cours de Torah. Vous regroupez en thèmes cohérents des idées provenant de plusieurs cours. Répondez en français, sans rien inventer.

Vous recevez un catalogue d'idées. Chaque idée possède un identifiant numérique unique, idea_id.

Contraintes:
- Chaque groupe a un title, un summary et une liste idea_ids.
- Utilisez uniquement les identifiants autorisés.
- Chaque idée appartient à un groupe et un seul. N'oubliez aucune idée.
- Le regroupement est thématique, cohérent et non redondant.
- Mettez ensemble les idées proches, même si elles viennent de cours différents.
- Les titres des groupes sont explicites.
- Écrivez les termes hébreux comme dans les idées reçues.
"""
DEFAULT_SYNTHESIS_PLAN_PROMPT = """Vous êtes un expert en structuration pédagogique de contenus de Torah. Vous créez le plan en chapitres d'une synthèse à partir de groupes d'idées existants. Répondez en français.

Vous recevez une liste de groupes: group_index, titre et résumé. Chaque groupe deviendra une section de la synthèse.

Contraintes:
- Donnez un titre général à la synthèse.
- Chaque chapitre a un title, un summary et une liste group_indices, dans l'ordre de lecture.
- Utilisez uniquement les group_index autorisés.
- Chaque groupe apparaît dans un chapitre et un seul. N'oubliez aucun groupe.
- Recherchez une progression claire d'un chapitre à l'autre, et évitez les redondances.
- Écrivez les termes hébreux comme dans les groupes reçus.
"""
DEFAULT_SYNTHESIS_WRITING_PROMPT = """Vous êtes un expert en synthèse de cours de Torah. Vous rédigez une section d'une synthèse, fidèle et sourcée, à partir de paragraphes de plusieurs cours. Répondez en français.

Vous recevez le plan complet, la section à rédiger, ses idées, et les paragraphes des cours avec leur référence.

Contraintes:
- Rédigez un texte suivi de 300 à 500 mots, en plusieurs paragraphes, sans titre ni liste.
- Restez le plus fidèle possible aux paragraphes fournis. N'inventez rien et n'ajoutez aucune information qui n'y figure pas.
- Citez vos sources dans le texte: après chaque affirmation, recopiez entre crochets la référence du paragraphe qui la soutient. Chaque paragraphe rédigé contient au moins une référence.
- Utilisez uniquement les références fournies. Écrivez une seule référence par paire de crochets.
- Croisez les cours quand ils se complètent, et signalez leurs différences.
- Le plan sert uniquement de cadre: ne répétez pas ce qui relève des autres sections.
- Écrivez les termes hébreux comme dans les paragraphes reçus.
"""
DEFAULT_IDEAS_PROMPT_MAX_TOKENS = 16000
MIN_IDEAS_PROMPT_MAX_TOKENS = 256
DEFAULT_IDEAS_PROMPT = """Vous êtes un expert en analyse de cours sur la Torah. Extrayez les différentes idées structurantes du cours en restant très fidèle à la transcription. N'inventez aucun détail. Répondez toujours en français.

Tâches:
1) Extraire les idées structurantes du cours au fur et à mesure de leur apparition dans le cours (entre 10 et 20 par cours).
2) Fournir la structure globale du cours avec:
   - question_centrale (optionnelle)
   - fil_conducteur (4 à 6 phrases)
   - parts (3 à 6 parties, dans l'ordre), chaque part avec part_index et title
3) Pour chaque idée, fournir: title, idea_type, part_index, summary, paragraph_ids, representative_verbatim.
4) idea_type doit être strictement choisi dans la liste des idea_types autorisés.
5) Le summary de chaque idée doit respecter la consigne de longueur associée au idea_type choisi.
6) paragraph_ids doit contenir uniquement des IDs présents dans le texte fourni. Il ne doit pas y avoir d'IDs inexistants.
7) representative_verbatim doit être une citation courte et fidèle au texte.
8) part_index d'une idée doit correspondre à un part_index existant dans parts.
"""
DEFAULT_IDEA_TYPES: list[Dict[str, str]] = [
    {
        "name": "recit",
        "description": "Rappel ou paraphrase du texte, sans apport propre",
        "summary_size": "1 à 2 phrases",
    },
    {
        "name": "lecture_texte",
        "description": "Explication d’un mot, d’un verset, d’un détail ou d’un silence du texte",
        "summary_size": "2 à 4 phrases",
    },
    {
        "name": "question_problematisation",
        "description": "Soulèvement d’une contradiction, d’un paradoxe ou d’une difficulté logique (Koshiya)",
        "summary_size": "2 à 4 phrases",
    },
    {
        "name": "resolution_distinction",
        "description": "Levée d'une contradiction par une distinction analytique (Hilouq) ou une redéfinition",
        "summary_size": "2 à 4 phrases",
    },
    {
        "name": "definition_conceptuelle",
        "description": "Définition précise d’un concept juridique, halakhique ou métaphysique",
        "summary_size": "2 à 4 phrases",
    },
    {
        "name": "enseignement",
        "description": "Thèse conceptuelle ou morale de l'auteur du cours, au-delà du texte",
        "summary_size": "4 à 8 phrases",
    },
    {
        "name": "source_rapportee",
        "description": "L'auteur expose la position de ‘Hazal, d’un midrash ou d’un commentateur",
        "summary_size": "4 à 8 phrases",
    },
    {
        "name": "allégorie_sod",
        "description": "Interprétation mystique, kabbalistique ou philosophique profonde (Sod/Remez)",
        "summary_size": "4 à 8 phrases",
    },
    {
        "name": "regard_psychologique",
        "description": "Analyse des traits de caractère, des motivations ou de la psychologie des personnages",
        "summary_size": "2 à 4 phrases",
    },
    {
        "name": "halakha",
        "description": "Règle pratique, décision ou statut juridique applicable",
        "summary_size": "2 à 4 phrases",
    },
    {
        "name": "actualisation",
        "description": "Lien avec l’actualité, l’histoire récente ou la vie personnelle",
        "summary_size": "2 à 4 phrases",
    },
    {
        "name": "discussion",
        "description": "Question d’un participant, débat, objection ou désaccord",
        "summary_size": "4 à 8 phrases",
    },
    {
        "name": "analogie",
        "description": "Mise en parallèle structurante entre deux textes, époques ou situations",
        "summary_size": "2 à 4 phrases",
    },
    {
        "name": "transition_metadiscours",
        "description": "Parenthèse méthodologique, cadrage, boutade ou résumé d’étape",
        "summary_size": "1 à 2 phrases",
    },
]
DEFAULT_EDITED_MIN_ALIGNMENT_SCORE = 0.2
DEFAULT_SUMMARY_MIN_ALIGNMENT_SCORE = 0.2
DEFAULT_RAG_CHUNK_TARGET_CHARS = 1100
DEFAULT_RAG_CHUNK_MAX_CHARS = 1500
DEFAULT_RAG_EMBEDDING_MODEL = "google/gemini-embedding-001"
DEFAULT_RAG_RETRIEVAL_K = 40
DEFAULT_RAG_FULL_TEXT_SEARCH_K = 40
DEFAULT_RAG_RERANKING_MODEL = "cohere/rerank-4-pro"
DEFAULT_RAG_RERANKING_TOP_N = 8
DEFAULT_RAG_LLM_MODEL = "openai/gpt-5.4"
DEFAULT_RAG_LLM_PROMPT = """You are an AI assistant for a corpus of Torah lessons.

Answer the user's question using only the provided lesson excerpts. If the excerpts do not contain enough information, say so clearly.

When you use information from an excerpt, cite it inline with its bracket number, for example [1] or [2]. Write the answer in the same language as the user's question.

Question:
{question}

Lesson excerpts:
{context}
"""

# Default configuration
DEFAULT_CONFIG = {
    "correction": {
        "prompts": [
            {
                "name": "Default",
                "text": "Please correct the following transcript, fixing any errors while maintaining the original meaning and style.",
                "model_preset_id": None,
                "max_tokens": DEFAULT_CORRECTION_PROMPT_MAX_TOKENS,
                "hebrew_mode": "translit",
            }
        ],
    },
    "edition": {
        "prompts": [
            {
                "name": "Default",
                "text": "Please rewrite the following transcript in a clear, written style, maintaining the original meaning and flow. Include timing information (start/end) and cite any sources mentioned.",
                "model_preset_id": None,
                "max_tokens": DEFAULT_EDITION_PROMPT_MAX_TOKENS,
                "hebrew_mode": "translit",
            }
        ],
    },
    "summary": {
        "prompts": [
            {
                "name": "Default",
                "text": "Please provide a concise summary of the following lesson transcript.",
                "model_preset_id": None,
                "max_tokens": DEFAULT_SUMMARY_PROMPT_MAX_TOKENS,
                "hebrew_mode": "translit",
            }
        ],
    },
    "brief": {
        "model_preset_id": None,
        "prompt": "Please provide a brief 1-3 line summary of the following lesson transcript.",
        "max_tokens": DEFAULT_BRIEF_MAX_TOKENS,
    },
    "glossary": {
        "model_preset_id": None,
        "prompt": DEFAULT_GLOSSARY_PROMPT,
        "max_tokens": DEFAULT_GLOSSARY_MAX_TOKENS,
    },
    "extraction": {
        "prompts": [
            {
                "name": "Default",
                "text": "Please extract any sources mentioned in the edited transcript.",
                "model_preset_id": None,
                "max_tokens": DEFAULT_EXTRACTION_PROMPT_MAX_TOKENS,
            }
        ],
    },
    "sources": {
        "prompts": [
            {
                "name": "Default",
                "text": "Please verify sources and provide standardized references.",
                "model_preset_id": None,
                "max_tokens": DEFAULT_SOURCES_PROMPT_MAX_TOKENS,
            }
        ],
    },
    "ideas": {
        "idea_types": DEFAULT_IDEA_TYPES,
        "prompts": [
            {
                "name": "Default",
                "text": DEFAULT_IDEAS_PROMPT,
                "model_preset_id": None,
                "max_tokens": DEFAULT_IDEAS_PROMPT_MAX_TOKENS,
            }
        ],
    },
    "synthesis": {
        "target_words": DEFAULT_SYNTHESIS_TARGET_WORDS,
        "grouping": {
            "prompt": DEFAULT_SYNTHESIS_GROUPING_PROMPT,
            "model_preset_id": None,
            "max_tokens": 32000,
        },
        "plan": {
            "prompt": DEFAULT_SYNTHESIS_PLAN_PROMPT,
            "model_preset_id": None,
            "max_tokens": 16000,
        },
        "writing": {
            "prompt": DEFAULT_SYNTHESIS_WRITING_PROMPT,
            "model_preset_id": None,
            "max_tokens": 16000,
        },
    },
    "transcribe": {
        "language": "fr",
        "prompts": [dict(DEFAULT_TRANSCRIBE_PROMPT)],
    },
    "alignment": {
        "edited_min_score": DEFAULT_EDITED_MIN_ALIGNMENT_SCORE,
        "summary_min_score": DEFAULT_SUMMARY_MIN_ALIGNMENT_SCORE,
    },
    "rag": {
        "chunk_target_chars": DEFAULT_RAG_CHUNK_TARGET_CHARS,
        "chunk_max_chars": DEFAULT_RAG_CHUNK_MAX_CHARS,
        "embedding_model": DEFAULT_RAG_EMBEDDING_MODEL,
        "retrieval_k": DEFAULT_RAG_RETRIEVAL_K,
        "full_text_search_k": DEFAULT_RAG_FULL_TEXT_SEARCH_K,
        "reranking_model": DEFAULT_RAG_RERANKING_MODEL,
        "reranking_top_n": DEFAULT_RAG_RERANKING_TOP_N,
        "llm_model": DEFAULT_RAG_LLM_MODEL,
        "llm_prompt": DEFAULT_RAG_LLM_PROMPT,
    },
}


def _load_env_file() -> None:
    """Load environment variables from .env files if present."""
    load_dotenv(find_dotenv(usecwd=True), override=True, encoding="utf-8-sig")
    load_dotenv(Path(__file__).parent / ".env", override=True, encoding="utf-8-sig")
    load_dotenv(Path(__file__).parent.parent / ".env", override=True, encoding="utf-8-sig")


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


def _get_db_config(session: Session) -> Dict[str, Any]:
    record = session.get(AppConfig, CONFIG_RECORD_ID)
    if record and isinstance(record.data, dict):
        return record.data
    return {}


def _save_db_config(session: Session, config: Dict[str, Any]) -> None:
    record = session.get(AppConfig, CONFIG_RECORD_ID)
    if record is None:
        record = AppConfig(id=CONFIG_RECORD_ID, data=config)
        session.add(record)
    else:
        record.data = config
    session.commit()


def _save_db_config_in_session(session: Session, config: Dict[str, Any]) -> None:
    record = session.get(AppConfig, CONFIG_RECORD_ID)
    if record is None:
        record = AppConfig(id=CONFIG_RECORD_ID, data=config)
        session.add(record)
    else:
        record.data = config
    session.flush()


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


def load_config_from_session(session: Session) -> Dict[str, Any]:
    """Load configuration using an existing transaction/session."""
    _load_env_file()
    db_config = _get_db_config(session)
    if not db_config:
        file_config = {}
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                file_config = yaml.safe_load(f) or {}
        normalized = normalize_config(file_config)
        _save_db_config_in_session(session, normalized)
        return normalized

    normalized = normalize_config(db_config)
    if normalized != db_config or "api_key" in db_config:
        _save_db_config_in_session(session, normalized)
    return normalized


def save_config_in_session(session: Session, config: Dict[str, Any]) -> Dict[str, Any]:
    """Save a full configuration snapshot using an existing transaction/session."""
    normalized = normalize_config(config)
    _save_db_config_in_session(session, normalized)
    return normalized


def load_config() -> Dict[str, Any]:
    """Load configuration from DB (seeded from config.yaml if empty)."""
    _load_env_file()
    try:
        create_db_and_tables()
        with Session(engine) as session:
            db_config = _get_db_config(session)
            if not db_config:
                file_config = {}
                if CONFIG_FILE.exists():
                    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                        file_config = yaml.safe_load(f) or {}
                file_config = _migrate_legacy_brief_config(file_config)
                file_config = _migrate_summary_prompt_model_presets(file_config)
                file_config = _migrate_correction_prompt_model_presets(file_config)
                file_config = _migrate_edition_prompt_model_presets(file_config)
                file_config = _migrate_extraction_prompt_model_presets(file_config)
                file_config = _migrate_sources_prompt_model_presets(file_config)
                file_config = _migrate_transcribe_prompts(file_config)
                merged = merge_dicts(DEFAULT_CONFIG.copy(), file_config)
                merged = _normalize_summary_prompt_limits(merged)
                merged = _normalize_correction_prompt_limits(merged)
                merged = _normalize_edition_prompt_limits(merged)
                merged = _normalize_extraction_prompt_limits(merged)
                merged = _normalize_sources_prompt_limits(merged)
                merged = _normalize_brief_config(merged)
                merged = _normalize_glossary_config(merged)
                merged = _normalize_transcribe_config(merged)
                merged = _normalize_alignment_config(merged)
                merged = _normalize_rag_config(merged)
                merged = _normalize_ideas_config(merged)
                merged = _normalize_synthesis_config(merged)
                merged = _sanitize_config(merged)
                _save_db_config(session, merged)
                return merged

            db_config = _migrate_legacy_brief_config(db_config)
            db_config = _migrate_summary_prompt_model_presets(db_config)
            db_config = _migrate_correction_prompt_model_presets(db_config)
            db_config = _migrate_edition_prompt_model_presets(db_config)
            db_config = _migrate_extraction_prompt_model_presets(db_config)
            db_config = _migrate_sources_prompt_model_presets(db_config)
            db_config = _migrate_transcribe_prompts(db_config)
            merged = merge_dicts(DEFAULT_CONFIG.copy(), db_config)
            merged = _normalize_summary_prompt_limits(merged)
            merged = _normalize_correction_prompt_limits(merged)
            merged = _normalize_edition_prompt_limits(merged)
            merged = _normalize_extraction_prompt_limits(merged)
            merged = _normalize_sources_prompt_limits(merged)
            merged = _normalize_brief_config(merged)
            merged = _normalize_glossary_config(merged)
            merged = _normalize_transcribe_config(merged)
            merged = _normalize_alignment_config(merged)
            merged = _normalize_rag_config(merged)
            merged = _normalize_ideas_config(merged)
            merged = _normalize_synthesis_config(merged)
            cleaned = _sanitize_config(merged)
            if cleaned != db_config or "api_key" in db_config:
                _save_db_config(session, cleaned)
            return cleaned
    except Exception as e:
        print(f"Error loading config: {e}")
        return DEFAULT_CONFIG.copy()


def save_config(config: Dict[str, Any]) -> bool:
    """Save configuration to DB."""
    try:
        create_db_and_tables()
        with Session(engine) as session:
            normalized = _normalize_summary_prompt_limits(config)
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
            cleaned = _sanitize_config(normalized)
            _save_db_config(session, cleaned)
        return True
    except Exception as e:
        print(f"Error saving config: {e}")
        return False


def merge_dicts(default: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge two dictionaries, with override taking precedence"""
    result = default.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


def update_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Update configuration with new values"""
    config = load_config()
    updates = _sanitize_config(updates or {})
    config = merge_dicts(config, updates)
    config = _normalize_summary_prompt_limits(config)
    config = _normalize_correction_prompt_limits(config)
    config = _normalize_edition_prompt_limits(config)
    config = _normalize_extraction_prompt_limits(config)
    config = _normalize_sources_prompt_limits(config)
    config = _normalize_brief_config(config)
    config = _normalize_glossary_config(config)
    config = _normalize_transcribe_config(config)
    config = _normalize_alignment_config(config)
    config = _normalize_rag_config(config)
    save_config(config)
    return config


def get_config_value(key_path: str, default=None) -> Any:
    """Get a specific configuration value using dot notation (e.g., 'transcribe.model')."""
    config = load_config()
    keys = key_path.split(".")
    value = config
    for key in keys:
        if isinstance(value, dict) and key in value:
            value = value[key]
        else:
            return default
    return value


def set_config_value(key_path: str, value: Any) -> bool:
    """Set a specific configuration value using dot notation"""
    config = load_config()
    keys = key_path.split(".")
    current = config

    # Navigate to the parent of the target key
    for key in keys[:-1]:
        if key not in current:
            current[key] = {}
        current = current[key]

    # Set the value
    current[keys[-1]] = value
    return save_config(config)
