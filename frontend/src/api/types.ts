/**
 * TypeScript interfaces mirroring the FastAPI backend response schemas.
 * Field names use snake_case as returned by the API — no transformation.
 */

// ── Shared sub-types ──────────────────────────────────────────────────────────

export interface Source {
  type: string | null
  work: string | null
  ref: string | null
  standard_slug: string | null
  original_text: string | null
  translation_text: string | null
  cited_excerpt: string | null
  confidence: number | null
  slug_retrieved: boolean | null
  verification_status:
    | 'exactly_found'
    | 'paraphrase_or_similar'
    | 'partially_found'
    | 'not_found'
    | 'reference_exists_but_text_differs'
    | null
  verification_confidence: number | null
  verification_explanation: string | null
  matched_text: string | null
}

/** Source row from the lesson_source table, linked to a specific lesson & paragraph. */
export interface LessonSource extends Source {
  id: number
  lesson_id: number
  paragraph_index: number
}

export interface Segment {
  start: number
  end: number
  text: string
}

export interface EditedParagraph {
  start: number
  end: number
  text: string
  sources?: Source[]  // kept for backward compat but may be empty
}

export interface EditedAlignment {
  start: number | null
  end: number | null
  match_score: number
  start_index: number | null
  end_index: number | null
}

export interface EditedTranscript {
  markdown: string
  sources: Source[][]
  alignment: EditedAlignment[]
  transcript_hash: string | null
  markdown_hash: string | null
  aligned_at: string | null
}

// ── Course ────────────────────────────────────────────────────────────────────

export interface Course {
  id: number
  hashid: string
  name: string
  description: string | null
  parent_id: number | null
  sort_order: number
  lessons?: LessonListItem[]
}

export interface CourseTreeNode {
  id: number
  hashid: string
  name: string
  description: string | null
  parent_id: number | null
  sort_order: number
  lesson_count: number
  children: CourseTreeNode[]
}

export interface CourseCreate {
  name: string
  description?: string | null
  parent_id?: number | null
}

export interface CourseUpdate {
  name?: string
  description?: string | null
  parent_id?: number | null
}

// ── Theme ─────────────────────────────────────────────────────────────────────

export interface Theme {
  id: number
  hashid: string
  name: string
  description: string | null
  parent_id: number | null
  sort_order: number
}

export interface ThemeTreeNode {
  id: number
  hashid: string
  name: string
  description: string | null
  parent_id: number | null
  sort_order: number
  lesson_count: number
  children: ThemeTreeNode[]
}

export interface ThemeCreate {
  name: string
  description?: string | null
  parent_id?: number | null
}

export interface ThemeUpdate {
  name?: string
  description?: string | null
  parent_id?: number | null
}

/** Name-based theme tree used by JSON export / import (no ids, portable across environments). */
export interface ThemeTransferNode {
  name: string
  description?: string | null
  children?: ThemeTransferNode[]
}

export interface ThemeExport {
  format: 'themes'
  version: number
  exported_at: string
  themes: ThemeTransferNode[]
}

export interface ThemeImportResult {
  created: number
  updated: number
  unchanged: number
  total: number
}

// ── Glossary ──────────────────────────────────────────────────────────────────

export type GlossaryType =
  | 'term'
  | 'expression'
  | 'quotation'
  | 'proper_name'
  | 'book'
  | 'author'
  | 'holiday'
  | 'place'
/** auto: follows the reader's Hebrew display settings; translit: always transliterated (Torah, HaShem...). */
export type GlossaryDisplayMode = 'auto' | 'translit'
export type GlossaryStatus = 'validated' | 'auto' | 'rejected'
export type GlossarySource = 'migration' | 'llm' | 'manual'

export const GLOSSARY_TYPES: readonly GlossaryType[] = [
  'term', 'expression', 'quotation', 'proper_name', 'book', 'author', 'holiday', 'place',
]
export const GLOSSARY_DISPLAY_MODES: readonly GlossaryDisplayMode[] = ['auto', 'translit']
export const GLOSSARY_STATUSES: readonly GlossaryStatus[] = ['validated', 'auto', 'rejected']
export const GLOSSARY_SOURCES: readonly GlossarySource[] = ['migration', 'llm', 'manual']

/** Hebrew-keyed glossary entry. hebrew_norm (unique key) and hebrew_cons are computed by the backend. */
export interface GlossaryEntry {
  id: number
  hashid: string
  hebrew: string
  hebrew_norm: string
  hebrew_cons: string
  translit: string | null
  aliases: string[]
  type: GlossaryType
  display_mode: GlossaryDisplayMode
  status: GlossaryStatus
  source: GlossarySource
  context_lesson: string | null
  context_paragraph: string | null
  translation: string | null
  sefaria_title: string | null
  sefaria_ref: string | null
  created_at: string
  updated_at: string
}

export interface GlossaryEntryCreate {
  hebrew: string
  translit?: string | null
  aliases?: string[]
  type?: GlossaryType
  display_mode?: GlossaryDisplayMode
  status?: GlossaryStatus
  source?: GlossarySource
  context_lesson?: string | null
  context_paragraph?: string | null
  translation?: string | null
  sefaria_title?: string | null
  sefaria_ref?: string | null
}

export type GlossaryEntryUpdate = Partial<GlossaryEntryCreate>

export interface GlossaryListParams {
  q?: string
  type?: GlossaryType
  status?: GlossaryStatus
  page?: number
  per_page?: number
}

export interface GlossaryEntryList {
  items: GlossaryEntry[]
  total: number
  page: number
  per_page: number
}

/** Response from POST /glossary/complete (task_id is null when nothing needs completion). */
export interface GlossaryCompletionLaunch {
  task_id: number | null
  pending_entries: number
}

/** What is shown in the body of the text for a Hebrew term. */
export type HebrewPrimaryForm = 'translit' | 'vocalized' | 'unvocalized'
/** What is added in parentheses after the primary form. */
export type HebrewSupplementForm = 'none' | 'alternate' | 'translation'
/** When the supplementary form is added. */
export type HebrewSupplementFrequency = 'first' | 'every'

/** How Hebrew terms are displayed in lessons (mirrors backend schemas.user_preference). */
export interface HebrewDisplaySettings {
  primary: HebrewPrimaryForm
  /** `alternate` = Hebrew when the primary form is the transliteration, transliteration otherwise. */
  supplement: HebrewSupplementForm
  frequency: HebrewSupplementFrequency
  /** Biblical verses and Talmud quotations always shown in Hebrew, whatever `primary` is. */
  quotations_in_hebrew: boolean
}

/** Display data of a glossary entry used in a lesson (GET /lessons/{id}/hebrew-terms). */
export interface LessonHebrewTerm {
  id: number
  hebrew: string
  hebrew_norm: string
  hebrew_cons: string
  translit: string | null
  type: GlossaryType
  display_mode: GlossaryDisplayMode
  translation: string | null
  sefaria_title: string | null
  sefaria_ref: string | null
  validated: boolean
}

/** The signed-in user's own preferences; `null` = never saved (use the defaults). */
export interface UserPreferences {
  hebrew_display: HebrewDisplaySettings | null
}

/** Latest glossary completion task (any status) and entries still awaiting completion. */
export interface GlossaryCompletionStatus {
  pending_entries: number
  task_id: number | null
  task_status: string | null
  task_error: string | null
  task_result: Record<string, unknown> | null
}

export interface GlossaryImportResult {
  created: number
  updated: number
  total: number
}

// ── Lesson ────────────────────────────────────────────────────────────────────

export type LessonStatus = 'draft' | 'in_progress' | 'review_requested' | 'revision_requested' | 'validated'
export type LessonWorkflowStep =
  | 'transcription'
  | 'edited'
  | 'sources'
  | 'summary'
  | 'brief'
export type LessonWorkflowStepStatus =
  | 'non_started'
  | 'failed'
  | 'to_review'
  | 'in_progress'
  | 'completed'
  | 'validated'

export interface LessonEditorAssignment {
  user_id: string
  user_name?: string | null
  assigned_at: string
  assigned_by: string | null
}

/** Lightweight shape returned by GET /lessons (list view). */
export interface LessonListItem {
  id: number
  hashid: string
  title: string
  date: string
  hebrew_year?: string | null
  hebrew_date?: string | null
  duration: number | null
  brief: string | null
  status: LessonStatus
  process_status: string | null
  step_statuses: Record<LessonWorkflowStep, LessonWorkflowStepStatus>
  deleted_at?: string | null
  deleted_by?: string | null
  edition_done?: boolean
  sources_done?: boolean
  summary_done?: boolean
  filename: string
  themes: Theme[]
  course: Course | null
  editors: LessonEditorAssignment[]
}

/** Full shape returned by GET /lessons/:hashid. */
export interface LessonDetail {
  id: number
  hashid: string
  title: string
  filename: string
  course_id: number | null
  date: string
  hebrew_year?: string | null
  hebrew_date?: string | null
  duration: number | null
  transcript: Segment[] | null
  corrected_transcript: Segment[] | null
  edited_transcript: EditedTranscript | null
  brief: string | null
  summary: string | null
  corrected_transcript_hebrew_mode: HebrewMode
  edited_transcript_hebrew_mode: HebrewMode
  summary_hebrew_mode: HebrewMode
  status: LessonStatus
  process_status: string | null
  step_statuses: Record<LessonWorkflowStep, LessonWorkflowStepStatus>
  deleted_at?: string | null
  deleted_by?: string | null
  theme_ids: number[]
  themes: Theme[]
  course: Course | null
  sources: LessonSource[]
  editors: LessonEditorAssignment[]
  /** Speakers in display order (see speakers_is_default). */
  speakers: LessonSpeaker[]
  /** True when the lesson has no explicit speakers and uses the default (first) speaker. */
  speakers_is_default: boolean
  transcript_metadata: Record<string, unknown> | null
  correction_metadata: Record<string, unknown> | null
  summary_metadata: Record<string, unknown> | null
  edited_metadata: Record<string, unknown> | null
  pdf_files: string[]
  legacy_url: string | null
}

export interface LessonCreate {
  title: string
  filename: string
  course_id?: number | null
  date?: string | null
  hebrew_year?: string | null
  duration?: number | null
  theme_ids?: number[] | null
  editor_ids?: string[] | null
  /** Speakers of the lesson; empty or missing uses the default speaker. */
  speaker_ids?: number[] | null
  pdf_files?: string[] | null
  legacy_url?: string | null
}

export interface LessonUpdate {
  title?: string
  filename?: string
  course_id?: number | null
  date?: string | null
  hebrew_year?: string | null
  duration?: number | null
  transcript?: Segment[] | null
  corrected_transcript?: Segment[] | null
  edited_transcript?: EditedTranscript | null
  brief?: string | null
  summary?: string | null
  process_status?: string | null
  step_statuses?: Record<LessonWorkflowStep, LessonWorkflowStepStatus> | null
  theme_ids?: number[] | null
  editor_ids?: string[] | null
  /** Replaces the lesson's speakers; [] goes back to the default speaker. */
  speaker_ids?: number[] | null
  transcript_metadata?: Record<string, unknown> | null
  correction_metadata?: Record<string, unknown> | null
  summary_metadata?: Record<string, unknown> | null
  edited_metadata?: Record<string, unknown> | null
  pdf_files?: string[] | null
  legacy_url?: string | null
}

export interface LessonBulkCsvImportResponse {
  updated_count: number
  skipped_count: number
  error_count: number
  updated_ids: number[]
  errors: string[]
}

/** Response from GET /lessons/:hashid/audio-url */
export interface AudioUrlResponse {
  url: string
}

/** Response from GET /lessons/:hashid/documents/:index/url */
export interface LessonDocumentUrlResponse {
  url: string
}

// ── Versioning / Audit ───────────────────────────────────────────────────────

export type ContentType =
  | 'title'
  | 'corrected_transcript'
  | 'edited_transcript'
  | 'brief'
  | 'summary'

export type VersionSource = 'human' | 'pipeline' | 'restore'
export type PreferenceVersionSource = 'human' | 'system' | 'restore'

export interface LessonVersion {
  id: string
  lesson_id: number
  content_type: ContentType
  version_number: number
  version_source: VersionSource
  created_at: string
  last_edited_at: string | null
  edit_count: number
  is_sealed: boolean
  sealed_at: string | null
  sealed_reason: string | null
  created_by_id: string | null
  change_summary: string | null
  parent_version_id: string | null
  restored_from_id: string | null
  restored_from_version_number?: number | null
  is_current: boolean
  hebrew_mode: HebrewMode
  content?: unknown
}

export interface PreferenceVersion {
  id: string
  version_number: number
  version_source: PreferenceVersionSource
  created_at: string
  last_edited_at: string | null
  edit_count: number
  is_sealed: boolean
  sealed_at: string | null
  sealed_reason: string | null
  created_by_id: string | null
  change_summary: string | null
  parent_version_id: string | null
  restored_from_id: string | null
  restored_from_version_number?: number | null
  is_current: boolean
  content?: unknown
}

export interface StructuredSegmentDiff {
  segment_index: number
  status: 'unchanged' | 'added' | 'removed' | 'modified'
  text_diff: string
}

export type VersionDiffResponse =
  | { type: 'text'; diff: string }
  | { type: 'structured'; segments: StructuredSegmentDiff[] }

export interface AuditLogRow {
  id: number
  occurred_at: string
  actor_id: string | null
  actor_role: string
  entity_type: string
  entity_id: string
  action: string
  payload: Record<string, unknown>
}

// ── Upload ────────────────────────────────────────────────────────────────────

/** Response from POST /upload/audio */
export interface UploadAudioResponse {
  filename: string
  original_filename: string
}

// ── Task ──────────────────────────────────────────────────────────────────────

export type TaskType =
  | 'transcription'
  | 'correction'
  | 'edition'
  | 'extraction'
  | 'sources'
  | 'summary'
  | 'brief'
  | 'glossary'
  | 'ideas'
  | 'synthesis_group'
  | 'synthesis_plan'
  | 'synthesis_write'

export type TaskStatus = 'pending' | 'running' | 'completed' | 'failed'

export interface Task {
  id: number
  task_type: TaskType
  status: TaskStatus
  start_date: string | null
  end_date: string | null
  duration: number | null
  parameters: Record<string, unknown> | null
  result: Record<string, unknown> | null
  error: string | null
  created_by_id: string | null
  created_at: string
}

export interface TaskCreate {
  task_type: TaskType
  parameters?: Record<string, unknown> | null
}

// ── Lesson ideas ──────────────────────────────────────────────────────────────

export interface LessonIdeaPart {
  part_index: number
  title: string
}

/** A paragraph of the edited text as it was when the ideas were extracted. */
export interface LessonIdeaParagraph {
  id: string
  index: number
  text: string
  is_heading: boolean
}

export interface LessonIdea {
  id: number
  position: number
  part_index: number
  title: string
  /** null: the LLM returned a type that is not configured */
  idea_type: string | null
  summary: string
  paragraph_ids: string[]
  verbatim: string
  verbatim_found: boolean
}

export interface LessonIdeas {
  id: number
  created_at: string
  /** The edited text has changed since the extraction. */
  is_outdated: boolean
  /** Mode of the generated texts; can differ from the edited text */
  hebrew_mode: HebrewMode
  /** Mode of the edited text the paragraphs were copied from */
  paragraphs_hebrew_mode: HebrewMode
  central_question: string | null
  main_thread: string
  parts: LessonIdeaPart[]
  ideas: LessonIdea[]
  paragraphs: LessonIdeaParagraph[]
}

// ── Booklets ──────────────────────────────────────────────────────────────────

export type BookletStatus = 'draft' | 'ready' | 'archived'
export type BookletItemType = 'lesson' | 'chapter'
/** synthesis: the lessons are the sources of a multi-document synthesis */
export type BookletType = 'collection' | 'synthesis'

export type BookletTemplateField =
  | 'title'
  | 'date'
  | 'hebrew_year'
  | 'duration'
  | 'corrected_transcript'
  | 'edited_transcript'
  | 'brief'
  | 'summary'
  | 'status'
  | 'themes'
  | 'course'

export interface Booklet {
  id: number
  title: string
  subtitle: string | null
  description: string | null
  status: BookletStatus
  booklet_type: BookletType
  cover_metadata: Record<string, unknown>
  template_data: BookletTemplateField[]
  template: string
  course_id: number | null
  created_at: string
  updated_at: string
  created_by_id: string | null
}

export interface BookletItem {
  id: number
  booklet_id: number
  position: number
  item_type: BookletItemType
  lesson_id: number | null
  custom_title: string | null
  custom_intro: string | null
  include_brief: boolean
  chapter_title: string | null
  chapter_subtitle: string | null
  chapter_body: string | null
  chapter_starts_new_page: boolean
  is_included: boolean
  added_at: string
  added_by_id: string | null
  lesson_title: string | null
  lesson_status: string | null
}

export interface BookletLessonItem {
  id: number
  booklet_id: number
  lesson_id: number
  position: number
  custom_title: string | null
  custom_intro: string | null
  include_brief: boolean
  is_included: boolean
  added_at: string
  added_by_id: string | null
  lesson_title: string | null
  lesson_status: string | null
}

export interface BookletDetail extends Booklet {
  items: BookletItem[]
  lessons: BookletLessonItem[]
}

export interface BookletListResponse {
  items: Booklet[]
  total: number
  offset: number
  limit: number
}

export interface BookletCreate {
  title: string
  booklet_type?: BookletType
  subtitle?: string | null
  description?: string | null
  cover_metadata?: Record<string, unknown>
  template_data?: BookletTemplateField[]
  template?: string
  course_id?: number | null
}

export interface BookletUpdate {
  title?: string
  booklet_type?: BookletType
  subtitle?: string | null
  description?: string | null
  cover_metadata?: Record<string, unknown>
  template_data?: BookletTemplateField[]
  template?: string
  course_id?: number | null
}

export type BookletTaskType =
  | 'transcription'
  | 'correction'
  | 'edition'
  | 'extraction'
  | 'sources'
  | 'summary'
  | 'brief'
  | 'ideas'

export interface BookletTaskLaunchItem {
  task_id: number
  lesson_id: number
  task_type: BookletTaskType
}

export interface BookletTasksLaunchRequest {
  task_types: string[]
  task_parameters_by_type?: Record<string, Record<string, unknown>>
  only_included_lessons?: boolean
  /** Limit the launch to these lessons of the booklet */
  lesson_ids?: number[]
}

export interface BookletTasksLaunchResponse {
  booklet_id: number
  lesson_ids: number[]
  task_types: BookletTaskType[]
  created_count: number
  tasks: BookletTaskLaunchItem[]
}

export interface BookletItemsCsvImportResponse {
  imported_count: number
  lesson_count: number
  chapter_count: number
  errors: string[]
}

// ── Syntheses ─────────────────────────────────────────────────────────────────

export interface SynthesisLessonStatus {
  lesson_id: number
  hashid: string
  title: string
  is_validated: boolean
  has_edited_text: boolean
  ideas_state: 'ready' | 'outdated' | 'missing' | 'in_progress'
  ideas_count: number
}

export interface SynthesisVersionSummary {
  id: number
  version_number: number
  is_current: boolean
  title: string | null
  angle: string | null
  target_words: number
  /** 0: the ideas are grouped, but the plan is not made yet */
  chapters_count: number
  sections_count: number
  /** Sections of the plan that have a text */
  written_sections_count: number
  /** The lessons of the booklet, or their ideas, have changed since the grouping. */
  is_outdated: boolean
  created_at: string
}

export interface BookletSynthesisOverview {
  lessons: SynthesisLessonStatus[]
  default_target_words: number
  /** Latest first */
  versions: SynthesisVersionSummary[]
  /** Latest synthesis task */
  task: {
    id: number
    task_type: 'synthesis_group' | 'synthesis_plan' | 'synthesis_write'
    status: TaskStatus
    error: string | null
    created_at: string
  } | null
}

export interface SynthesisIdea {
  id: number
  lesson_id: number
  title: string
  idea_type: string | null
  summary: string
}

/** A section is one group of ideas. */
export interface SynthesisSection {
  id: number
  title: string
  summary: string
  idea_ids: number[]
  /** Markdown with citations such as [E12:P003]; empty when not written */
  content: string
  content_revision: number
  /** Edited by hand since it was written by the LLM */
  is_edited: boolean
  content_report: { unknown_references: number; uncited_paragraphs: number } | null
}

export interface SynthesisChapter {
  id: number
  title: string
  summary: string
  sections: SynthesisSection[]
}

export interface SynthesisLessonReference {
  id: number
  hashid: string
  title: string
}

/** A lesson paragraph that a section can cite. */
export interface SynthesisParagraph {
  reference: string
  lesson_id: number
  text: string
}

/** A cited paragraph. Lesson and text are null if the lesson was deleted. */
export interface SynthesisCitation {
  reference: string
  number: number
  lesson_id: number | null
  text: string | null
}

export interface SynthesisVersion {
  id: number
  version_number: number
  is_current: boolean
  revision: number
  title: string | null
  angle: string | null
  target_words: number
  chapters: SynthesisChapter[]
  /** All the groups before the plan is made; then the ones that are not in the plan */
  unplanned_sections: SynthesisSection[]
  ideas: SynthesisIdea[]
  unassigned_idea_ids: number[]
  lessons: SynthesisLessonReference[]
  /** Numbered in the order of the plan */
  citations: SynthesisCitation[]
  hebrew_terms: LessonHebrewTerm[]
}

/** The ranges are computed by the server when both bounds are null. */
export interface SynthesisGroupRequest {
  angle: string | null
  target_words: number | null
  min_groups: number | null
  max_groups: number | null
  use_flex: boolean
}

export interface SynthesisPlanRequest {
  min_chapters: number | null
  max_chapters: number | null
  use_flex: boolean
}

export interface SynthesisSectionUpdate {
  id: number
  title: string
  summary: string
}

/** The whole plan: every section of the version must appear exactly once. */
export interface SynthesisPlanUpdate {
  revision: number
  title: string | null
  chapters: { id: number | null; title: string; summary: string; sections: SynthesisSectionUpdate[] }[]
  unplanned_sections: SynthesisSectionUpdate[]
}

/** Writes the sections without text, unless another scope is given. */
export interface SynthesisWriteRequest {
  /** Only this section, even if it already has a text */
  section_id?: number
  /** All the sections, in a new version with the same plan */
  rewrite_all?: boolean
  use_flex: boolean
}

export interface SynthesisSectionTextUpdate {
  content_revision: number
  content: string
}

export interface SynthesisExportOptions {
  format: 'md' | 'docx' | 'pdf'
  lang: string
  include_table_of_contents: boolean
  include_cited_paragraphs: boolean
  /** Hebrew display of the document; omitted = exported as stored */
  hebrew?: HebrewDisplaySettings
}

/** Finished synthesis, as shown to readers. */
export interface PublishedSynthesisSummary {
  booklet_id: number
  title: string
  updated_at: string
}

export interface PublishedSynthesisList {
  /** Latest first */
  items: PublishedSynthesisSummary[]
  hebrew_terms: LessonHebrewTerm[]
}

export interface PublishedSection {
  id: number
  title: string
  content: string
}

export interface PublishedSynthesis extends PublishedSynthesisSummary {
  chapters: { id: number; title: string; sections: PublishedSection[] }[]
  citations: SynthesisCitation[]
  lessons: SynthesisLessonReference[]
  hebrew_terms: LessonHebrewTerm[]
}

// ── Search ────────────────────────────────────────────────────────────────────

export interface SearchMatchSegment {
  start: number
  end: number
  text: string
  score: number
  exact: boolean
}

export interface SearchLessonResult {
  id: number
  hashid: string
  title: string
  date: string
  duration: number | null
  brief: string | null
  filename: string
  themes: Theme[]
  course: Course | null
  matches: SearchMatchSegment[]
  match_count: number
  best_score: number
}

export interface SearchParams {
  q: string
  course_id?: number
  theme_id?: number
}

export interface RagSearchRequest {
  question: string
  lesson_ids?: number[]
  variant?: 'edited' | 'summary'
}

export interface RagSearchCitation {
  reference_number: number
  chunk_id: number
  lesson_id: number
  lesson_hashid: string
  lesson_title: string
  lesson_course_path: string | null
  lesson_date: string
  variant: 'edited' | 'summary'
  chunk_index: number
  previous_paragraph: string
  snippet: string
  score: number
}

export interface RagSearchResponse {
  answer: string
  citations: RagSearchCitation[]
}

// ── Config ────────────────────────────────────────────────────────────────────

export interface LLMConfig {
  provider: string
  model: string
  prompt: string
  prompts?: NamedPrompt[]
  temperature: number
  max_tokens: number
}

/** Names of the prompts that can be chosen (`prompt_type`) when launching each step. */
export type TaskPromptNames = Record<
  'transcribe' | 'correction' | 'edition' | 'extraction' | 'sources' | 'summary' | 'ideas',
  string[]
>

export interface NamedPrompt {
  name: string
  text: string
}

export interface SummaryConfig {
  prompts: SummaryPromptConfig[]
}

/**
 * How a text (transcription, edition, summary) represents Hebrew terms.
 * - translit: transliterated (e.g. "techouva")
 * - native: Hebrew alphabet (e.g. "תְּשׁוּבָה")
 * - partial: legacy translit text partially converted to native
 */
export type HebrewMode = 'translit' | 'native' | 'partial'

export const HEBREW_MODES: readonly HebrewMode[] = ['translit', 'native', 'partial']

export const DEFAULT_HEBREW_MODE: HebrewMode = 'translit'

export interface EditionPromptConfig {
  name: string
  text: string
  model_preset_id: number | null
  max_tokens: number
  hebrew_mode: HebrewMode
}

export interface EditionConfig {
  prompts: EditionPromptConfig[]
}

export interface CorrectionPromptConfig {
  name: string
  text: string
  model_preset_id: number | null
  max_tokens: number
  hebrew_mode: HebrewMode
}

export interface CorrectionConfig {
  prompts: CorrectionPromptConfig[]
}

export interface ExtractionPromptConfig {
  name: string
  text: string
  model_preset_id: number | null
  max_tokens: number
}

export interface ExtractionConfig {
  prompts: ExtractionPromptConfig[]
}

export interface IdeaPromptConfig {
  name: string
  text: string
  model_preset_id: number | null
  max_tokens: number
}

export interface IdeaTypeConfig {
  name: string
  description: string
  /** Length instruction given to the LLM, e.g. "2 à 4 phrases" */
  summary_size: string
}

export interface IdeasConfig {
  idea_types: IdeaTypeConfig[]
  prompts: IdeaPromptConfig[]
}

export type SynthesisStepKey = 'grouping' | 'plan' | 'writing'

export interface SynthesisStepConfig {
  prompt: string
  model_preset_id: number | null
  max_tokens: number
}

export interface SynthesisConfig extends Record<SynthesisStepKey, SynthesisStepConfig> {
  /** Default target length of a synthesis */
  target_words: number
}

export interface SourcesPromptConfig {
  name: string
  text: string
  model_preset_id: number | null
  max_tokens: number
}

export interface SourcesConfig {
  prompts: SourcesPromptConfig[]
}

export interface BriefConfig {
  model_preset_id: number | null
  max_tokens: number
  prompt: string
}

/** LLM completion of glossary entries without transliteration (config.glossary). */
export interface GlossaryCompletionConfig {
  model_preset_id: number | null
  max_tokens: number
  prompt: string
}

export interface SummaryPromptConfig {
  name: string
  text: string
  model_preset_id: number | null
  max_tokens: number
  hebrew_mode: HebrewMode
}

export const TRANSCRIBE_MODES = ['asr', 'multimodal'] as const
export type TranscribeMode = (typeof TRANSCRIBE_MODES)[number]

/** One transcription configuration of Preferences › Transcription; a task picks one by name. */
export interface TranscribePrompt {
  name: string
  mode: TranscribeMode
  /** ASR (Deepgram) model */
  model: string
  /** ASR: prefix of the segments spoken by the audience */
  audience_segment_prefix: string
  /** Multimodal: audio-capable model preset */
  model_preset_id: number | null
  /** Multimodal: audio-capable preset for chunks the main model refuses (content moderation) */
  fallback_model_preset_id: number | null
  /** Multimodal prompt (empty: built-in default prompt) */
  text: string
  /** Multimodal: how Hebrew terms are written in the transcript (default: native). */
  hebrew_mode: HebrewMode
  /** Multimodal: no correction step is needed after the transcription. */
  skip_correction: boolean
  /** Multimodal: extract new Hebrew terms into the glossary at the end of the transcription. */
  add_glossary_terms: boolean
}

export interface TranscribeConfig {
  /** Language of the lessons (all configurations) */
  language: string
  prompts: TranscribePrompt[]
}

export interface RagConfig {
  chunk_target_chars: number
  chunk_max_chars: number
  embedding_model: string
  retrieval_k: number
  full_text_search_k: number
  reranking_model: string
  reranking_top_n: number
  llm_model: string
  llm_prompt: string
}

export interface AppConfig {
  correction: CorrectionConfig
  edition: EditionConfig
  extraction: ExtractionConfig
  sources: SourcesConfig
  source_types: Record<string, string>
  summary: SummaryConfig
  ideas: IdeasConfig
  synthesis: SynthesisConfig
  brief: BriefConfig
  glossary: GlossaryCompletionConfig
  transcribe: TranscribeConfig
  alignment?: {
    edited_min_score: number
    summary_min_score: number
  }
  rag: RagConfig
}

export interface ModelPreset {
  id: number
  name: string
  provider: string
  model_id: string
  temperature: number
  cost_input_per_m_tokens: number
  cost_output_per_m_tokens: number
  flex_cost_ratio: number
  thinking_mode: Record<string, unknown>
  supports_audio_input: boolean
  created_at: string
  updated_at: string
}

export interface ModelPresetCreate {
  name: string
  provider: string
  model_id: string
  temperature: number
  cost_input_per_m_tokens: number
  cost_output_per_m_tokens: number
  flex_cost_ratio: number
  thinking_mode: Record<string, unknown>
  supports_audio_input: boolean
}

/** Preset as exported / imported in JSON: keeps its id (referenced by configuration). */
export interface ModelPresetTransfer extends ModelPresetCreate {
  id: number
}

export interface ModelPresetExport {
  format: 'model_presets'
  version: number
  exported_at: string
  presets: ModelPresetTransfer[]
}

export interface ModelPresetImportResult {
  created: number
  updated: number
  unchanged: number
  total: number
  ids_not_in_file: number[]
}

export interface ModelPresetUpdate {
  name?: string
  provider?: string
  model_id?: string
  temperature?: number
  cost_input_per_m_tokens?: number
  cost_output_per_m_tokens?: number
  flex_cost_ratio?: number
  thinking_mode?: Record<string, unknown>
  supports_audio_input?: boolean
}

// ── Speakers ──────────────────────────────────────────────────────────────────

/** A speaker; the audio is fetched separately (speakersApi.voiceSample). */
export interface Speaker {
  id: number
  name: string
  /** Display order; the first speaker is the default speaker of a lesson. */
  sort_order: number
  has_voice_sample: boolean
  voice_sample_format: string | null
  voice_sample_duration: number | null
  voice_sample_size: number | null
  created_at: string
  updated_at: string
}

export interface SpeakerCreate {
  name: string
}

export interface SpeakerUpdate {
  name?: string
}

/** A speaker as listed on a lesson. */
export interface LessonSpeaker {
  id: number
  name: string
  has_voice_sample: boolean
}
