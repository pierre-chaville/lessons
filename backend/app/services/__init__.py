"""Business logic services."""

from .llm_utils import get_llm_model
from .correction import correct_transcript, correct_transcript_async
from .edition import edit_transcript, edit_transcript_async
from .extract_sources import SourceExtractionTruncatedError, extract_sources, extract_sources_async
from .summary import (
    generate_brief,
    generate_brief_async,
    generate_summary,
    generate_summary_async,
)
from .transcribe import transcribe_lesson, transcribe_audio
from .multimodal_transcribe import (
    correction_skip_reason,
    is_multimodal_transcription_enabled,
    transcribe_lesson_multimodal,
)
from .sources import verify_lesson_sources, verify_lesson_sources_async
from .audit import log_event, get_lesson_audit_log, query_audit_log, AuditLogFilters
from .versioning import (
    update_content,
    seal_current_version,
    seal_all_current_versions,
    restore_version,
    list_versions,
    get_version,
    compute_diff,
)

__all__ = [
    "get_llm_model",
    "correct_transcript",
    "correct_transcript_async",
    "edit_transcript",
    "edit_transcript_async",
    "extract_sources",
    "extract_sources_async",
    "SourceExtractionTruncatedError",
    "generate_brief",
    "generate_brief_async",
    "generate_summary",
    "generate_summary_async",
    "transcribe_lesson",
    "transcribe_audio",
    "transcribe_lesson_multimodal",
    "is_multimodal_transcription_enabled",
    "correction_skip_reason",
    "verify_lesson_sources",
    "verify_lesson_sources_async",
    "log_event",
    "get_lesson_audit_log",
    "query_audit_log",
    "AuditLogFilters",
    "update_content",
    "seal_current_version",
    "seal_all_current_versions",
    "restore_version",
    "list_versions",
    "get_version",
    "compute_diff",
]