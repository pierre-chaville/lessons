# Plan – `transcription` step (multimodal LLM) in the bench

Goal: compare multimodal models and transcription prompts on the audio of the bench lessons,
against the same gold as the correction (`corrected.md`), and against the current chain
ASR (Deepgram, `initial.md`) + LLM correction. The target behaviour is described in the README
([Transcription](README.md#transcription-multimodal-planned)); this file lists the work.

## Decisions

- **Audio**: added by hand as `audio.<ext>` in each lesson folder of `data/extracts` and
  `data/full` (no download from R2). Extract folders may hold the extract or the whole lesson:
  the bench only uses `[0, audio_end]`. Like the rest of `data/`, the audio files are private
  and git-ignored (as is the `results/audio/` cache).
- **Hebrew**: native mode only: Hebrew must be written in Hebrew script. A right Hebrew word
  written in Latin script (transliterated) counts as **half an error** in hebrew_identification.
  All the gold files (`corrected.md`, extracts and full) are already in Hebrew script.
- **No correction after the transcription** (`skip_correction`): its output goes straight to
  the metrics, and to `edition` in pipeline mode.

## Starting point

- App: `services/multimodal_transcribe.py`. The building blocks are pure and reusable:
  `analyze_audio` (ffmpeg silencedetect), `plan_chunks`, `split_audio`, `transcribe_chunks`
  (bounded concurrency, `ChunkOutputTruncatedError` on `max_tokens`). The orchestration
  (`transcribe_lesson_multimodal`) is tied to the DB (lesson, preset, config) and to R2.
- Bench: every step goes through an adapter of `steps.py` with a **text** input; the cache key
  hashes the input text; the metrics align output and gold by identical segments, otherwise
  compare the whole text as a single unit (`metrics/text.units`).
- Dataset: the extracts are the first 10–15 min of each lesson (timestamps start at ~0 s).
- hebrew_identification counts `latin_correct` as right today (value = (exact +
  spelling_variant + prefix_variant + latin_correct) / gold Hebrew words).

## Phase 0 – App: one function for "audio file → segments" (done)

So that the bench runs the same code as the app (rule of `steps.py`), without the DB.

1. `services/multimodal_transcribe.py`:
   ```python
   async def transcribe_audio_file(
       source: Path, llm: Any, prompt: str, *, work_dir: Path | None = None,
       min_seconds: float = MIN_CHUNK_SECONDS, target_seconds: float = TARGET_CHUNK_SECONDS,
       max_seconds: float = MAX_CHUNK_SECONDS, max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
       max_retries: int = MAX_RETRIES,
   ) -> AudioTranscription:  # segments, duration, silences_detected, hard_cuts, chunks, chunks_without_speech
   ```
   Silence analysis, plan, split (in a temporary directory removed afterwards, ffmpeg run in a
   thread) and chunk calls; no glossary, no Hebrew merge. Rejects inconsistent chunk lengths
   (`0 < min <= target <= max`). `AudioTranscription.report()` gives the statistics in the
   format of the task report. `transcribe_lesson_multimodal` calls it (behaviour and report
   unchanged).
2. `max_retries` threaded through `transcribe_chunks` → `transcribe_chunk_with_retry`
   (`max_retries=1` = no retry, as the bench needs; `< 1` rejected).
3. Tests (`tests/test_multimodal_transcribe.py`): `max_retries` respected, chunk lengths
   forwarded to the plan and validated (ffmpeg mocked), `transcribe_audio_file` on real audio
   (statistics, silent chunk, chunk files removed), lesson report keys unchanged.

## Phase 1 – Dataset: audio of the lessons (done)

1. `dataset.py`:
   - `TASK_DATASET` replaced by `TASK_DATASETS` (task → tuple of kinds), `transcription` on
     `("extracts", "full")`; `TASK_FILES["transcription"] = ("corrected.md",)`, `initial.md`
     optional (baseline row); `run.py` adapted (config validation, jobs per step);
   - audio lookup: exactly one `audio.{mp3,m4a,wav,ogg,flac}` (case-insensitive extension); error
     when missing (only if a selected task uses audio: `needs_audio`), several or empty; never
     reported as an unexpected file; `LessonItem.audio_path`, never read as text;
   - `LessonItem.audio_end`: `meta.audio_end` (positive number, not before the end of
     `corrected.md`), default = end of the last segment of `corrected.md` + 1 s;
   - `describe` shows the audio file and its span.
2. `bench/audio.py` (no ffmpeg call in `dataset.py`):
   - `validate_audio(item)`, called by `--check` for the lessons of the audio tasks: duration
     from the file header (fast); error when ffmpeg is missing, the file unreadable, or the audio
     shorter than `corrected.md` (1 s tolerance); a file longer than needed is fine;
   - `prepare_audio(item) -> PreparedAudio(path, source_sha256, audio_end, source_duration, cut)`
     for phase 2: the source when it fits `[0, audio_end]` (+ 2 s), else the cut, re-encoded with
     the app's `CHUNK_AUDIO_ARGS` into `results/audio/<sha256[:16]>_<audio_end>_v1.mp3` (atomic
     write, reused while the source content and `audio_end` are the same);
     `PreparedAudio.cache_key` = source sha256 + span, for the generation cache key.
3. Audio added by hand for 3 extracts: `*-MMO` (whole lessons of 80–91 min, cut to 10–14 min;
   2–4 s per cut the first time).
4. Tests (`bench/tests/test_audio_dataset.py`): audio lookup and errors, `audio_end` default /
   meta / invalid, cut and cache reuse, cache key on content and span, missing ffmpeg (real
   ffmpeg on generated tones).
5. Fixed on the way: `elements` of `edited_ideas.yaml` was reported as an unknown key.

## Phase 2 – Runner and adapter

1. `steps.py`:
   - `transcription(text, *, item, provider, model, prompt, params, timeout)`: `text` is
     ignored, the input is the (cut) audio of the item. Builds the LLM like the other adapters
     (`_build_llm`, default `max_tokens` 8000), wraps it to count tokens (text and audio) and
     detect errors, calls `transcribe_audio_file` in a temporary directory, applies the legacy
     glossary (`glossary` param), `extract_glossary` as in `correction` (without merging the
     segments). Returns the transcript formatted with `dataset.format_transcript`.
   - Param validation: `{min_chunk_s, target_chunk_s, max_chunk_s, max_concurrency, glossary, extract_glossary}`
     (min ≤ target ≤ max).
   - `estimate_transcription`: audio duration × `audio_tokens_per_second` + prompt tokens ×
     number of chunks (≈ duration / 60); output ≈ characters of `corrected.md` / 3.5.
   - `VERSIONS["transcription"] = "1"`.
   - `ChunkOutputTruncatedError` → non-retryable `StepError`.
2. `run.py`:
   - input of task `transcription`: only `raw` = audio; `--check` rejects `gold` / `pipeline`;
   - cache key: audio sha256 + `audio_end` in place of the hash of the input text;
   - `--check`: provider `openai` or `openrouter` only for this task; ffmpeg available
     (`ffmpeg_executable()`);
   - `pipeline`: `edition` accepts `from_step: transcription` (the output is already in
     transcript format: check `_parse_input_transcript` and the word groups of edition with
     60 s segments). `--check` rejects `correction` with `from_step: transcription` (not evaluated).
3. Pricing (`configs/pricing.yaml` + `run.load_pricing` / `compute_cost`): optional
   `audio_price` and `audio_tokens_per_second`; cost = text tokens × input price + audio tokens ×
   audio price + output; the OpenRouter cost wins when reported. Read the audio tokens from
   `usage_metadata.input_token_details.audio` (LangChain): check what OpenAI and OpenRouter
   actually return before relying on it.
4. Tests: plan / cache key (same audio + same params = cache hit, audio or `audio_end` changed =
   new call), config validation, estimate, adapter with a mocked LLM (no network).

## Phase 3 – Metrics

1. Time alignment (`metrics/text.py`): `units(..., by_time=True)`. When the segments differ,
   group the gold segments into the output segments by the middle of each gold segment; gold
   segments outside every chunk (chunk answered `NONE`) form their own units with an empty
   output. Used by the correction metrics for task `transcription` (the task is passed to
   the metrics, or an `align: time` option set by default for this task). Unit start = chunk
   start (the judge and the review app keep their timestamps).
2. `metrics/hebrew.analyze` and `correction_judge` use these units (`segment_aligned` becomes
   `"segment" | "time" | None` in the details). Judge context: `context_segments` counts gold
   segments around the chunk; the "raw transcription" part of the judge prompt is omitted
   (there is no text input), or replaced by the ASR `initial.md` of the same time span (option
   `asr_context`, default false, so as not to bias the judge towards the ASR).
3. Half error for transliteration: option `latin_weight` (0–1, default 1) of
   hebrew_identification, value = (exact + spelling_variant + prefix_variant + latin_weight ×
   latin_correct) / gold Hebrew words. Default 1 keeps the correction scores unchanged; for task
   `transcription` the default becomes 0.5 (overridable in the campaign). The other categories
   are unchanged (`unvocalized`: right word in Hebrew script without vowel points stays an
   error, as in correction; `latin_uncorrected` cannot occur, there is no input text).
   wer_french and wer_rendered do not count transliteration as an error (as today): the penalty
   lives in hebrew_identification only, and hebrew_script_rate reports compliance separately.
4. New metric `metrics/chunk_integrity.py` (deterministic): per unit, gold words deleted / gold
   words and output words inserted / output words, plus detection of repetition loops (n-gram
   repeated ≥ k times); value = share of units under `max_deleted` / `max_inserted` (default
   0.3); details: failing units (time range, ratios, cause).
5. `run.validate_config`: allowed metrics per task. For `transcription`: hebrew_identification,
   hebrew_script_rate, vocalized_rate, wer_french, wer_rendered, correction_judge,
   chunk_integrity; the transliterated metrics (wer, wer_norm, wer_fold, hebrew_term_accuracy,
   cer) and `edit_precision_recall` / `overcorrection_rate` are rejected.
6. Tests: time grouping (gold segments straddling two chunks, `NONE` chunk, empty output),
   `latin_weight` (0.5 and 1 on a hand-made example), chunk_integrity (skipped chunk, translated
   chunk, loop), hand-made examples as the existing ones.

## Phase 4 – Review app

1. `review_app/data.py`: `INPUT_FILES["transcription"] = "initial.md"` (column "ASR"),
   grey row "ASR (initial.md)" in `metrics_table.baseline_row` (when `initial.md` exists).
2. Lesson view: the Hebrew-script segment view of correction, on the time units (one block per
   chunk). `latin_correct` keeps its orange color (instruction not respected).
3. Audio player: endpoint `/api/.../lessons/<lesson>/audio` (the cut audio, served with HTTP
   Range, read-only), a ▶ button per unit plays `[start, end]`. Essential to settle the gold
   suspects (who heard right: the gold or the model?).
4. Dashboard: same metric columns for `transcription` and `correction` (same gold) so the two
   tables can be read side by side.

## Phase 5 – Prompts, campaign, first run

1. `prompts/transcription/standard_he_V1.md` = `DEFAULT_PROMPT` of the app; one file per native
   transcription configuration of the app worth testing (Preferences > Transcription).
   `OUTPUT_INSTRUCTIONS` stays appended by the code, as in the app.
2. `configs/campaign-2026-12_transcription.yaml`: 2–4 multimodal models (OpenRouter: Gemini,
   GPT audio…), extracts, `repeats: 2`, the metrics of phase 3, and the `correction` step on the
   same lessons (Hebrew-script prompt) for the ASR + correction comparison.
3. `--dry-run`, then `--limit 1` to compare estimated and actual cost (audio tokens per second
   of each model) and adjust `audio_tokens_per_second` in `pricing.yaml`.
4. Full run; review the gold suspects by listening; fix the gold where needed (bump
   `dataset_version`).
5. Then: `edition` with `input_source: pipeline`, `from_step: transcription` on the extracts;
   on the full lessons (~90 chunks each, once the cost per minute is known) transcription →
   edition → summary.

## Caveat

`corrected.md` was made by correcting the ASR transcript. Words the ASR dropped may be missing
from the gold, and a model that hears them is penalized. The `correction_judge` gold suspects
(`who_is_right: model`) and the audio player of phase 4 are the way to find and fix these cases.

## Out of scope

- Transliterated mode (Hebrew in Latin script) as a target.
- Correction of the multimodal output.
- Testing other chunk lengths: possible with the step params of phase 2, no extra work.
