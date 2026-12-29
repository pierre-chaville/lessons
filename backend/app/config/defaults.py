"""Default processing configuration: prompts, models and limits."""

from typing import Any, Dict

from app.schemas.common import HebrewMode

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
