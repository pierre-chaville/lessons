"""Baseline: the schema of the production database on 2026-12-30.

On an empty database, this creates every table. On a database that the former
startup migrations created, it creates only the missing tables, after checking
that the existing ones have the expected columns.

The tables are written out here on purpose: a migration must not change when the
models do.

Revision ID: 20261230_01
Revises:
Create Date: 2026-12-30
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261230_01"
down_revision = None
branch_labels = None
depends_on = None

# Last version that updates the schema when it starts.
LAST_STARTUP_MIGRATIONS_COMMIT = "9d48f81"


class Vector(sa.types.UserDefinedType):
    """The vector type of the pgvector extension."""

    cache_ok = True

    def get_col_spec(self, **_kw) -> str:
        return "vector"


metadata = sa.MetaData()

sa.Table(
    "app_config",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("data", sa.JSON()),
    sa.PrimaryKeyConstraint("id", name="app_config_pkey"),
)

sa.Table(
    "audit_log",
    metadata,
    sa.Column("id", sa.BigInteger()),
    sa.Column("occurred_at", sa.DateTime(), nullable=False),
    sa.Column("actor_id", sa.String()),
    sa.Column("actor_role", sa.String(), nullable=False),
    sa.Column("entity_type", sa.String(), nullable=False),
    sa.Column("entity_id", sa.String(), nullable=False),
    sa.Column("action", sa.String(), nullable=False),
    sa.Column("payload", postgresql.JSONB(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="audit_log_pkey"),
    sa.Index("ix_audit_action", "action"),
    sa.Index("ix_audit_actor_id", "actor_id"),
    sa.Index("ix_audit_entity_timeline", "entity_type", "entity_id", "occurred_at"),
    sa.Index("ix_audit_log_action", "action"),
    sa.Index("ix_audit_log_actor_id", "actor_id"),
    sa.Index("ix_audit_log_entity_id", "entity_id"),
    sa.Index("ix_audit_log_entity_type", "entity_type"),
    sa.Index("ix_audit_log_occurred_at", "occurred_at"),
    sa.Index("ix_audit_occurred_at", "occurred_at"),
)

sa.Table(
    "course",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("name", sa.String(), nullable=False),
    sa.Column("description", sa.String()),
    sa.Column("parent_id", sa.Integer()),
    sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
    sa.PrimaryKeyConstraint("id", name="course_pkey"),
    sa.ForeignKeyConstraint(["parent_id"], ["course.id"], name="course_parent_id_fkey"),
)

sa.Table(
    "glossary_entry",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("hebrew", sa.String(), nullable=False),
    sa.Column("hebrew_norm", sa.String(), nullable=False),
    sa.Column("hebrew_cons", sa.String(), nullable=False),
    sa.Column("translit", sa.String()),
    sa.Column("aliases", postgresql.JSONB(), nullable=False),
    sa.Column("type", sa.String(), nullable=False),
    sa.Column("display_mode", sa.String(), server_default=sa.text("'auto'"), nullable=False),
    sa.Column("status", sa.String(), nullable=False),
    sa.Column("source", sa.String(), nullable=False),
    sa.Column("context_lesson", sa.String()),
    sa.Column("context_paragraph", sa.Text()),
    sa.Column("translation", sa.String()),
    sa.Column("sefaria_title", sa.String()),
    sa.Column("sefaria_ref", sa.String()),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="glossary_entry_pkey"),
    sa.Index("ix_glossary_entry_hebrew_cons", "hebrew_cons"),
    sa.Index("ix_glossary_entry_hebrew_norm", "hebrew_norm", unique=True),
    sa.Index("ix_glossary_entry_status", "status"),
    sa.Index("ix_glossary_entry_translit", "translit"),
    sa.Index("ix_glossary_entry_type", "type"),
)

sa.Table(
    "glossary_legacy_entry",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("standard", sa.String(), nullable=False),
    sa.Column("variations", postgresql.JSONB(), nullable=False),
    sa.Column("exact_case", sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="glossary_legacy_entry_pkey"),
    sa.Index("ix_glossary_legacy_entry_standard", "standard"),
)

sa.Table(
    "model_preset",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("name", sa.String(), nullable=False),
    sa.Column("provider", sa.String(), nullable=False),
    sa.Column("model_id", sa.String(), nullable=False),
    sa.Column("temperature", sa.Double(), nullable=False),
    sa.Column("cost_input_per_m_tokens", sa.Double(), nullable=False),
    sa.Column("cost_output_per_m_tokens", sa.Double(), nullable=False),
    sa.Column("thinking_mode", sa.JSON()),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.Column("flex_cost_ratio", sa.Double(), server_default=sa.text("0.5"), nullable=False),
    sa.Column("supports_audio_input", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    sa.PrimaryKeyConstraint("id", name="model_preset_pkey"),
    sa.Index("ix_model_preset_created_at", "created_at"),
    sa.Index("ix_model_preset_name", "name"),
    sa.Index("ix_model_preset_provider", "provider"),
)

sa.Table(
    "preference_version",
    metadata,
    sa.Column("id", sa.Uuid()),
    sa.Column("content", postgresql.JSONB(), nullable=False),
    sa.Column("version_number", sa.Integer(), nullable=False),
    sa.Column("version_source", sa.String(), nullable=False),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("last_edited_at", sa.DateTime()),
    sa.Column("edit_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
    sa.Column("is_sealed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    sa.Column("sealed_at", sa.DateTime()),
    sa.Column("sealed_reason", sa.String()),
    sa.Column("created_by_id", sa.String()),
    sa.Column("change_summary", sa.String()),
    sa.Column("parent_version_id", sa.Uuid()),
    sa.Column("restored_from_id", sa.Uuid()),
    sa.Column("is_current", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    sa.PrimaryKeyConstraint("id", name="preference_version_pkey"),
    sa.ForeignKeyConstraint(["parent_version_id"], ["preference_version.id"], name="preference_version_parent_version_id_fkey"),
    sa.ForeignKeyConstraint(["restored_from_id"], ["preference_version.id"], name="preference_version_restored_from_id_fkey"),
    sa.UniqueConstraint("version_number", name="uq_preference_version_number"),
    sa.Index("ix_one_current_preference_version", "is_current", unique=True, postgresql_where=sa.text("(is_current = true)")),
    sa.Index("ix_preference_version_created_at", "created_at"),
    sa.Index("ix_preference_version_created_by_id", "created_by_id"),
    sa.Index("ix_preference_version_id", "id"),
)

sa.Table(
    "sefaria_cache",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("type", sa.String()),
    sa.Column("work", sa.String()),
    sa.Column("ref", sa.String()),
    sa.Column("he_ref", sa.String()),
    sa.Column("standard_slug", sa.String(), nullable=False),
    sa.Column("text_english", sa.String()),
    sa.Column("text_hebrew", sa.String()),
    sa.Column("fetched_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="sefaria_cache_pkey"),
    sa.Index("ix_sefaria_cache_standard_slug", "standard_slug", unique=True),
)

sa.Table(
    "speaker",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("name", sa.String(), nullable=False),
    sa.Column("sort_order", sa.Integer(), nullable=False),
    sa.Column("voice_sample", sa.LargeBinary()),
    sa.Column("voice_sample_format", sa.String()),
    sa.Column("voice_sample_duration", sa.Double()),
    sa.Column("voice_sample_size", sa.Integer()),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="speaker_pkey"),
    sa.Index("ix_speaker_sort_order", "sort_order"),
)

sa.Table(
    "task",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("task_type", sa.String(), nullable=False),
    sa.Column("status", sa.String(), nullable=False),
    sa.Column("start_date", sa.DateTime()),
    sa.Column("end_date", sa.DateTime()),
    sa.Column("duration", sa.Double()),
    sa.Column("parameters", sa.JSON()),
    sa.Column("result", sa.JSON()),
    sa.Column("error", sa.String()),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("created_by_id", sa.String()),
    sa.PrimaryKeyConstraint("id", name="task_pkey"),
)

sa.Table(
    "theme",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("name", sa.String(), nullable=False),
    sa.Column("description", sa.Text()),
    sa.Column("parent_id", sa.Integer()),
    sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
    sa.PrimaryKeyConstraint("id", name="theme_pkey"),
    sa.ForeignKeyConstraint(["parent_id"], ["theme.id"], name="theme_parent_id_fkey"),
)

sa.Table(
    "user_preference",
    metadata,
    sa.Column("user_id", sa.String()),
    sa.Column("hebrew_display", postgresql.JSONB()),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("user_id", name="user_preference_pkey"),
)

sa.Table(
    "booklet",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("title", sa.String(), nullable=False),
    sa.Column("subtitle", sa.String()),
    sa.Column("description", sa.String()),
    sa.Column("status", sa.String(), nullable=False),
    sa.Column("cover_metadata", postgresql.JSONB(), nullable=False),
    sa.Column("template_data", postgresql.JSONB(), nullable=False),
    sa.Column("template", sa.String(), server_default=sa.text("'default'"), nullable=False),
    sa.Column("course_id", sa.Integer()),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.Column("created_by_id", sa.String()),
    sa.Column("booklet_type", sa.String(), server_default=sa.text("'collection'"), nullable=False),
    sa.PrimaryKeyConstraint("id", name="booklet_pkey"),
    sa.ForeignKeyConstraint(["course_id"], ["course.id"], name="booklet_course_id_fkey", ondelete="SET NULL"),
    sa.Index("ix_booklet_course_id", "course_id"),
    sa.Index("ix_booklet_created_at", "created_at"),
    sa.Index("ix_booklet_created_by_id", "created_by_id"),
    sa.Index("ix_booklet_status", "status"),
)

sa.Table(
    "lesson",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("title", sa.String(), nullable=False),
    sa.Column("date", sa.DateTime(), nullable=False),
    sa.Column("course_id", sa.Integer()),
    sa.Column("filename", sa.String(), nullable=False),
    sa.Column("duration", sa.Double()),
    sa.Column("transcript", sa.JSON()),
    sa.Column("corrected_transcript", sa.JSON()),
    sa.Column("edited_transcript", sa.JSON()),
    sa.Column("brief", sa.String()),
    sa.Column("summary", sa.String()),
    sa.Column("transcript_metadata", sa.JSON()),
    sa.Column("correction_metadata", sa.JSON()),
    sa.Column("summary_metadata", sa.JSON()),
    sa.Column("edited_metadata", sa.JSON()),
    sa.Column("themes_json", sa.String()),
    sa.Column("process_status", sa.String()),
    sa.Column("status", sa.String(), server_default=sa.text("'draft'"), nullable=False),
    sa.Column("step_statuses", sa.JSON()),
    sa.Column("rag_summary_current_hash", sa.String()),
    sa.Column("rag_summary_stored_hash", sa.String()),
    sa.Column("rag_edited_current_hash", sa.String()),
    sa.Column("rag_edited_stored_hash", sa.String()),
    sa.Column("hebrew_year", sa.String()),
    sa.Column("pdf_files", sa.JSON()),
    sa.Column("legacy_url", sa.String()),
    sa.Column("deleted_at", sa.DateTime()),
    sa.Column("deleted_by", sa.String()),
    sa.Column("corrected_transcript_hebrew_mode", sa.String(), server_default=sa.text("'translit'"), nullable=False),
    sa.Column("edited_transcript_hebrew_mode", sa.String(), server_default=sa.text("'translit'"), nullable=False),
    sa.Column("summary_hebrew_mode", sa.String(), server_default=sa.text("'translit'"), nullable=False),
    sa.PrimaryKeyConstraint("id", name="lesson_pkey"),
    sa.ForeignKeyConstraint(["course_id"], ["course.id"], name="lesson_course_id_fkey"),
)

sa.Table(
    "booklet_generation",
    metadata,
    sa.Column("id", sa.Uuid()),
    sa.Column("booklet_id", sa.Integer(), nullable=False),
    sa.Column("status", sa.String(), nullable=False),
    sa.Column("format", sa.String(), nullable=False),
    sa.Column("requested_at", sa.DateTime(), nullable=False),
    sa.Column("started_at", sa.DateTime()),
    sa.Column("completed_at", sa.DateTime()),
    sa.Column("requested_by_id", sa.String()),
    sa.Column("file_path", sa.String()),
    sa.Column("file_size_bytes", sa.Integer()),
    sa.Column("file_hash", sa.String()),
    sa.Column("file_mime", sa.String()),
    sa.Column("content_snapshot", postgresql.JSONB(), nullable=False),
    sa.Column("parameters", postgresql.JSONB(), nullable=False),
    sa.Column("error", sa.String()),
    sa.PrimaryKeyConstraint("id", name="booklet_generation_pkey"),
    sa.ForeignKeyConstraint(["booklet_id"], ["booklet.id"], name="booklet_generation_booklet_id_fkey", ondelete="CASCADE"),
    sa.Index("ix_booklet_generation_booklet_id", "booklet_id"),
    sa.Index("ix_booklet_generation_id", "id"),
    sa.Index("ix_booklet_generation_requested_at", "requested_at"),
    sa.Index("ix_booklet_generation_requested_by_id", "requested_by_id"),
    sa.Index("ix_booklet_generation_status", "status"),
)

sa.Table(
    "booklet_item",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("booklet_id", sa.Integer(), nullable=False),
    sa.Column("position", sa.Integer(), nullable=False),
    sa.Column("item_type", sa.String(), nullable=False),
    sa.Column("lesson_id", sa.Integer()),
    sa.Column("custom_title", sa.String()),
    sa.Column("custom_intro", sa.String()),
    sa.Column("include_brief", sa.Boolean(), nullable=False),
    sa.Column("chapter_title", sa.String()),
    sa.Column("chapter_subtitle", sa.String()),
    sa.Column("chapter_body", sa.String()),
    sa.Column("chapter_starts_new_page", sa.Boolean(), nullable=False),
    sa.Column("is_included", sa.Boolean(), nullable=False),
    sa.Column("added_at", sa.DateTime(), nullable=False),
    sa.Column("added_by_id", sa.String()),
    sa.PrimaryKeyConstraint("id", name="booklet_item_pkey"),
    sa.ForeignKeyConstraint(["booklet_id"], ["booklet.id"], name="booklet_item_booklet_id_fkey", ondelete="CASCADE"),
    sa.ForeignKeyConstraint(["lesson_id"], ["lesson.id"], name="booklet_item_lesson_id_fkey", ondelete="RESTRICT"),
    sa.Index("ix_booklet_item_added_by_id", "added_by_id"),
    sa.Index("ix_booklet_item_booklet_id", "booklet_id"),
    sa.Index("ix_booklet_item_item_type", "item_type"),
    sa.Index("ix_booklet_item_lesson_id", "lesson_id"),
    sa.Index("ix_booklet_item_position", "position"),
)

sa.Table(
    "booklet_synthesis",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("booklet_id", sa.Integer(), nullable=False),
    sa.Column("version_number", sa.Integer(), nullable=False),
    sa.Column("is_current", sa.Boolean(), nullable=False),
    sa.Column("title", sa.String()),
    sa.Column("angle", sa.String()),
    sa.Column("target_words", sa.Integer(), nullable=False),
    sa.Column("extraction_ids", sa.JSON(), nullable=False),
    sa.Column("generation_metadata", sa.JSON(), nullable=False),
    sa.Column("revision", sa.Integer(), nullable=False),
    sa.Column("created_by_id", sa.String()),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="booklet_synthesis_pkey"),
    sa.ForeignKeyConstraint(["booklet_id"], ["booklet.id"], name="booklet_synthesis_booklet_id_fkey", ondelete="CASCADE"),
    sa.Index("ix_booklet_synthesis_booklet_id", "booklet_id"),
    sa.Index("uq_booklet_synthesis_current", "booklet_id", unique=True, postgresql_where=sa.text("is_current")),
    sa.Index("uq_booklet_synthesis_version", "booklet_id", "version_number", unique=True),
)

sa.Table(
    "content_version",
    metadata,
    sa.Column("id", sa.Uuid()),
    sa.Column("lesson_id", sa.Integer(), nullable=False),
    sa.Column("content_type", sa.String(), nullable=False),
    sa.Column("content", postgresql.JSONB(), nullable=False),
    sa.Column("version_number", sa.Integer(), nullable=False),
    sa.Column("version_source", sa.String(), nullable=False),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("last_edited_at", sa.DateTime()),
    sa.Column("edit_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
    sa.Column("is_sealed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    sa.Column("sealed_at", sa.DateTime()),
    sa.Column("sealed_reason", sa.String()),
    sa.Column("created_by_id", sa.String()),
    sa.Column("change_summary", sa.String()),
    sa.Column("parent_version_id", sa.Uuid()),
    sa.Column("restored_from_id", sa.Uuid()),
    sa.Column("is_current", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    sa.Column("hebrew_mode", sa.String(), server_default=sa.text("'translit'"), nullable=False),
    sa.PrimaryKeyConstraint("id", name="content_version_pkey"),
    sa.ForeignKeyConstraint(["lesson_id"], ["lesson.id"], name="content_version_lesson_id_fkey", ondelete="CASCADE"),
    sa.ForeignKeyConstraint(["parent_version_id"], ["content_version.id"], name="content_version_parent_version_id_fkey"),
    sa.ForeignKeyConstraint(["restored_from_id"], ["content_version.id"], name="content_version_restored_from_id_fkey"),
    sa.UniqueConstraint("lesson_id", "content_type", "version_number", name="uq_content_version_number"),
    sa.Index("ix_content_version_content_type", "content_type"),
    sa.Index("ix_content_version_created_at", "created_at"),
    sa.Index("ix_content_version_created_by_id", "created_by_id"),
    sa.Index("ix_content_version_id", "id"),
    sa.Index("ix_content_version_lesson_id", "lesson_id"),
    sa.Index("ix_content_version_lesson_type", "lesson_id", "content_type"),
    sa.Index("ix_one_current_per_type", "lesson_id", "content_type", unique=True, postgresql_where=sa.text("(is_current = true)")),
)

sa.Table(
    "lesson_chunk",
    metadata,
    sa.Column("id", sa.BigInteger()),
    sa.Column("variant", sa.String(), nullable=False),
    sa.Column("previous_paragraph", sa.Text(), server_default=sa.text("''"), nullable=False),
    sa.Column("content", sa.Text(), nullable=False),
    sa.Column("embedding", Vector(), nullable=False),
    sa.Column("lesson_id", sa.Integer(), nullable=False),
    sa.Column("chunk_index", sa.Integer(), nullable=False),
    sa.Column("content_tsv", postgresql.TSVECTOR(), sa.Computed("to_tsvector('simple'::regconfig, COALESCE(content, ''::text))", persisted=True)),
    sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
    sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
    sa.PrimaryKeyConstraint("id", name="lesson_chunk_pkey"),
    sa.ForeignKeyConstraint(["lesson_id"], ["lesson.id"], name="lesson_chunk_lesson_id_fkey", ondelete="CASCADE"),
    sa.UniqueConstraint("lesson_id", "variant", "chunk_index", name="lesson_chunk_lesson_id_variant_chunk_index_key"),
    sa.CheckConstraint("variant IN ('edited', 'summary')", name="lesson_chunk_variant_check"),
    sa.Index("ix_lesson_chunk_content_tsv", "content_tsv", postgresql_using="gin"),
    sa.Index("ix_lesson_chunk_lesson_variant", "lesson_id", "variant"),
    sa.Index("ix_lesson_chunk_variant_chunk", "variant", "chunk_index"),
)

sa.Table(
    "lesson_editor",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("lesson_id", sa.Integer(), nullable=False),
    sa.Column("user_id", sa.String(), nullable=False),
    sa.Column("assigned_at", sa.DateTime(), nullable=False),
    sa.Column("assigned_by", sa.String()),
    sa.PrimaryKeyConstraint("id", name="lesson_editor_pkey"),
    sa.ForeignKeyConstraint(["lesson_id"], ["lesson.id"], name="lesson_editor_lesson_id_fkey"),
    sa.Index("ix_lesson_editor_lesson_id", "lesson_id"),
    sa.Index("ix_lesson_editor_user_id", "user_id"),
)

sa.Table(
    "lesson_idea_extraction",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("lesson_id", sa.Integer(), nullable=False),
    sa.Column("is_current", sa.Boolean(), nullable=False),
    sa.Column("paragraphs", sa.JSON(), nullable=False),
    sa.Column("source_hash", sa.String(), nullable=False),
    sa.Column("central_question", sa.String()),
    sa.Column("main_thread", sa.String(), nullable=False),
    sa.Column("parts", sa.JSON(), nullable=False),
    sa.Column("hebrew_mode", sa.String(), nullable=False),
    sa.Column("extraction_metadata", sa.JSON(), nullable=False),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="lesson_idea_extraction_pkey"),
    sa.ForeignKeyConstraint(["lesson_id"], ["lesson.id"], name="lesson_idea_extraction_lesson_id_fkey", ondelete="CASCADE"),
    sa.Index("ix_lesson_idea_extraction_lesson_id", "lesson_id"),
    sa.Index("uq_lesson_idea_extraction_current", "lesson_id", unique=True, postgresql_where=sa.text("is_current")),
)

sa.Table(
    "lesson_source",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("lesson_id", sa.Integer(), nullable=False),
    sa.Column("paragraph_index", sa.Integer(), nullable=False),
    sa.Column("type", sa.String()),
    sa.Column("work", sa.String()),
    sa.Column("ref", sa.String()),
    sa.Column("standard_slug", sa.String()),
    sa.Column("original_text", sa.String()),
    sa.Column("translation_text", sa.String()),
    sa.Column("cited_excerpt", sa.String()),
    sa.Column("confidence", sa.Double()),
    sa.Column("slug_retrieved", sa.Boolean()),
    sa.Column("verification_status", sa.String()),
    sa.Column("verification_confidence", sa.Double()),
    sa.Column("verification_explanation", sa.String()),
    sa.Column("matched_text", sa.String()),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="lesson_source_pkey"),
    sa.ForeignKeyConstraint(["lesson_id"], ["lesson.id"], name="lesson_source_lesson_id_fkey"),
    sa.Index("ix_lesson_source_lesson_id", "lesson_id"),
    sa.Index("ix_lesson_source_standard_slug", "standard_slug"),
)

sa.Table(
    "lesson_speaker",
    metadata,
    sa.Column("lesson_id", sa.Integer()),
    sa.Column("speaker_id", sa.Integer()),
    sa.PrimaryKeyConstraint("lesson_id", "speaker_id", name="lesson_speaker_pkey"),
    sa.ForeignKeyConstraint(["lesson_id"], ["lesson.id"], name="lesson_speaker_lesson_id_fkey", ondelete="CASCADE"),
    sa.ForeignKeyConstraint(["speaker_id"], ["speaker.id"], name="lesson_speaker_speaker_id_fkey", ondelete="CASCADE"),
    sa.Index("ix_lesson_speaker_speaker_id", "speaker_id"),
)

sa.Table(
    "lesson_idea",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("extraction_id", sa.Integer(), nullable=False),
    sa.Column("position", sa.Integer(), nullable=False),
    sa.Column("part_index", sa.Integer(), nullable=False),
    sa.Column("title", sa.String(), nullable=False),
    sa.Column("idea_type", sa.String()),
    sa.Column("summary", sa.String(), nullable=False),
    sa.Column("paragraph_ids", sa.JSON(), nullable=False),
    sa.Column("verbatim", sa.String(), nullable=False),
    sa.Column("verbatim_found", sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="lesson_idea_pkey"),
    sa.ForeignKeyConstraint(["extraction_id"], ["lesson_idea_extraction.id"], name="lesson_idea_extraction_id_fkey", ondelete="CASCADE"),
    sa.Index("ix_lesson_idea_extraction_id", "extraction_id"),
)

sa.Table(
    "synthesis_chapter",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("synthesis_id", sa.Integer(), nullable=False),
    sa.Column("position", sa.Integer(), nullable=False),
    sa.Column("title", sa.String(), nullable=False),
    sa.Column("summary", sa.String(), nullable=False),
    sa.PrimaryKeyConstraint("id", name="synthesis_chapter_pkey"),
    sa.ForeignKeyConstraint(["synthesis_id"], ["booklet_synthesis.id"], name="synthesis_chapter_synthesis_id_fkey", ondelete="CASCADE"),
    sa.Index("ix_synthesis_chapter_synthesis_id", "synthesis_id"),
)

sa.Table(
    "synthesis_section",
    metadata,
    sa.Column("id", sa.Integer()),
    sa.Column("synthesis_id", sa.Integer(), nullable=False),
    sa.Column("chapter_id", sa.Integer()),
    sa.Column("position", sa.Integer(), nullable=False),
    sa.Column("title", sa.String(), nullable=False),
    sa.Column("summary", sa.String(), nullable=False),
    sa.Column("idea_ids", sa.JSON(), nullable=False),
    sa.Column("content", sa.String(), server_default=sa.text("''"), nullable=False),
    sa.Column("content_revision", sa.Integer(), server_default=sa.text("0"), nullable=False),
    sa.Column("is_edited", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    sa.Column("content_report", sa.JSON()),
    sa.PrimaryKeyConstraint("id", name="synthesis_section_pkey"),
    sa.ForeignKeyConstraint(["chapter_id"], ["synthesis_chapter.id"], name="synthesis_section_chapter_id_fkey", ondelete="SET NULL"),
    sa.ForeignKeyConstraint(["synthesis_id"], ["booklet_synthesis.id"], name="synthesis_section_synthesis_id_fkey", ondelete="CASCADE"),
    sa.Index("ix_synthesis_section_chapter_id", "chapter_id"),
    sa.Index("ix_synthesis_section_synthesis_id", "synthesis_id"),
)


def missing_columns(connection: sa.Connection) -> list[str]:
    """Columns of the baseline that the existing tables do not have."""
    inspector = sa.inspect(connection)
    existing_tables = set(inspector.get_table_names())
    missing = []
    for table in metadata.sorted_tables:
        if table.name in existing_tables:
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            missing += [f"{table.name}.{column.name}" for column in table.columns if column.name not in existing]
    return missing


def upgrade() -> None:
    connection = op.get_bind()
    missing = missing_columns(connection)
    if missing:
        raise RuntimeError(
            f"This database is older than the baseline. Missing columns: {', '.join(missing)}. "
            f"Start the API once with commit {LAST_STARTUP_MIGRATIONS_COMMIT}, then run the migrations again."
        )
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    metadata.create_all(connection)


def downgrade() -> None:
    raise NotImplementedError("The baseline cannot be undone: it would delete every table.")
