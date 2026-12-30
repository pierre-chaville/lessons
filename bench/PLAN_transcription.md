# Plan – `transcription` step (multimodal LLM) in the bench

Goal: compare multimodal models and transcription prompts on the audio of the bench lessons,
against the same gold as the correction (`corrected.md`), and against the current chain
ASR (Deepgram, `initial.md`) + LLM correction. The target behaviour is described in the README
([Transcription](README.md#transcription-multimodal)); this file lists the work.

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

- App: `services/transcription/multimodal_transcribe.py`. The building blocks are pure and reusable:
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

1. `services/transcription/multimodal_transcribe.py`:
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

## Phase 2 – Runner and adapter (done)

1. `steps.py`:
   - `transcription(text, *, item, provider, model, prompt, params, timeout)`: `text` is
     ignored (empty), the input is `bench.audio.prepare_audio(item)` (source or cut). Builds the
     LLM with `_build_llm` (default `max_tokens` = the app's `CHUNK_MAX_TOKENS`), wraps it in
     `RecordingLLM`, calls `transcribe_audio_file` (`max_retries=1`) in a temporary directory,
     applies the legacy glossary (`glossary`), `extract_glossary` as in `correction` (segments not
     merged). Segment times rounded to whole seconds (`format_transcript`).
   - Failures: provider other than openai / openrouter, unknown params, inconsistent chunk
     lengths, missing / short audio, truncated chunk, ffmpeg error → non-retryable `StepError`;
     a failed chunk call → retryable, with the tokens already used; every chunk `NONE` →
     retryable failure.
   - `RecordingLLM` also records the audio tokens (`usage_metadata.input_token_details.audio`,
     checked on langchain-openai 1.8.5) and the OpenRouter cost (`response_metadata.token_usage.cost`):
     `cost_usd` = that cost when every answered call reported one, else None.
     `StepError` carries `audio_tokens_in`.
   - `estimate_transcription(text, prompt, params, *, item)`: text part only, prompt + output
     instructions × chunks (`audio_end` / target), output ≈ `corrected.md` (or 3.5 tokens/s).
   - `VERSIONS["transcription"] = 1`; contract: optional `audio_tokens_in` in the result.
2. `run.py`:
   - `input_source(config, name, step)`: `raw` by default for an audio task, whatever the campaign
     default; `--check` rejects another value;
   - `Job.input_key` = `bench.audio.audio_input_key(item)` (`audio:<sha256>:<audio_end>`, hash
     cached per file size / mtime), used instead of the hash of `input_text` (cache key and
     `input_sha`), `input_text = ""` (no text input for the metrics: see phase 3). Text steps keep
     exactly the same cache keys;
   - lessons without audio are skipped (listed in the plan);
   - `--check`: provider `openai` / `openrouter` for audio steps, ffmpeg available, `correction`
     cannot take its input from a transcription step; `edition` can (`from_step: transcription`);
   - estimate: audio tokens = `audio_end` × `audio_tokens_per_second`, shown in the plan.
3. Pricing: `audio_price` (× flex ratio with `--flex`) and `audio_tokens_per_second` (default
   32) in `configs/pricing.yaml`; `compute_cost(price, tokens_in, tokens_out, audio_tokens_in,
   audio_price)`; `execute` uses the reported cost, plus the failed attempts priced from their
   tokens.
4. Tests (`bench/tests/test_transcription_step.py`): adapter on real ffmpeg audio with a fake LLM
   (segments, tokens, reported cost, chunk params, failures), estimate, audio pricing, planning
   (input key, estimate, skip), cache key on content and span, pipeline edition, config
   validation, execution cost.
5. Checked on the 3 `*-MMO` lessons: `--check` OK, `--dry-run` 6 calls (2 repeats) estimated
   $0.18 with gemini-3.8-flash (no `audio_price` in pricing.yaml yet: audio at the input price).

## Phase 3 – Metrics (done)

1. Time alignment (`metrics/text.py`): `time_units(reference, output)`: one unit per output
   segment (audio chunk) with the gold segments whose middle falls in it; gold segments outside
   every chunk (chunk answered `NONE`) grouped by run into units with an empty output; time order.
   `aligned_units(reference, output, align)` -> (units, `"segment" | "time" | None`): segments
   when the output keeps them, else time units when `align: time`, else the whole text. `Unit`
   gained `end` and `gold_indices`. `units()` is unchanged (bool), so the correction metrics and
   their details do not change.
2. `metrics/hebrew.analyze(..., align)` uses `aligned_units`; `UnitAnalysis` gained `end` /
   `gold_indices`, `Analysis` gained `alignment` (`segment_aligned` kept as a bool, the new detail
   `alignment` holds the mode). Option `align` (checked with `glossary`) in hebrew_identification,
   hebrew_script_rate, vocalized_rate, wer_french, wer_rendered, correction_judge.
   correction_judge: discrepancies labelled with the chunk span; block `### Audio chunk [...]`
   (gold segments of the chunk, output, context gold segments before / after); option
   `task: transcription` switches the prompt intro ("transcribed by a multimodal model from the
   audio", `who_is_right` hint without raw transcription; the correction prompt is unchanged);
   option `asr_context` (default false) adds the `initial.md` segments of the chunk span as a hint
   and puts `initial.md` in `judge_inputs`. Estimate for a not yet generated transcription: one
   block per 60 s of gold, 6 verdicts each.
3. `latin_weight` (0–1, default 1) in hebrew_identification: value = (exact + spelling_variant +
   prefix_variant + latin_weight × latin_correct) / gold Hebrew words; details `latin_weight`,
   counts unchanged.
4. `metrics/chunk_integrity.py`: per unit, `lost` (gold words not matched as is) and `extra`
   (output words not matched), words keyed as the Hebrew alignment (Hebrew skeleton, Latin
   folded); causes `no_output`, `no_gold`, `lost` > `max_lost`, `extra` > `max_extra` (0.3),
   `loop` (n-gram ≤ 10 repeated ≥ 3 times in a row over ≥ 12 words, more than in the gold);
   units under `min_words` (5) on both sides not counted; value = share of units without failure.
   (Renamed from the planned `max_deleted` / `max_inserted`: a Levenshtein alignment turns a
   translated chunk into substitutions, so "not matched" is what catches it.)
5. Task defaults and allowed metrics (`score.py`): `TASK_METRICS["transcription"]` (the 7 metrics
   above), checked by `run.validate_config`; `TASK_METRIC_DEFAULTS["transcription"]` merged under
   the campaign options by `metric_specs(step, task)` (task given, or the `task` key of the step:
   the review app `Campaign.step` now sets it), so the stored options show them: `align: time`,
   hebrew_identification `latin_weight: 0.5`, correction_judge `task: transcription`.
   `reference_text` / `REFERENCE_FILES`: `transcription` → `corrected.md`.
6. Tests (`bench/tests/test_transcription_metrics.py`, 23): time grouping (straddling segment,
   `NONE` chunk, gaps in order, fallbacks), Hebrew metrics on time units, `latin_weight` 1 / 0.5,
   chunk_integrity (skipped, translated, loop, repetition of the gold, faithful), judge by chunk
   (blocks, prompt, `asr_context`, inputs, estimate), defaults merge and override, allowed
   metrics, scoring of a planned transcription job.
7. Checked on the 3 `-MMO` lessons: gold segments last ~2 s; 1, 2 and 7 of them straddle a
   planned chunk boundary (silence detection on the cut audio): the cost of the midpoint grouping
   is a few words per lesson.

## Phase 4 – Review app (done)

1. `review_app/metrics_table.baseline_row`: grey row "ASR (initial.md)" for `transcription`, the
   raw transcript scored with the same metrics and options (judge excepted; lessons without
   `initial.md` left out). `data.INPUT_FILES["transcription"] = "initial.md"`; the lesson payload
   gives the ASR transcript as `input` (Full texts tab).
2. `data._transcription_rows`: one row per audio chunk, built from each model's
   `text.time_units` (the units of the metrics) and matched across models by their gold segments
   (else by span); cells from `segment_view.output_cell` with an empty input, so the counters
   equal the metric details (checked on the real lesson: wrong_word, missing and the judge levels
   per model); judge verdicts found by the chunk label; `no_text` (chunk answered `NONE`) and
   `other_chunk` cells; ASR column = `initial.md` segments whose middle falls in the span; each gold
   segment of the row carried with its raw text and its ASR segment. `_view_options` shared with
   the correction view. Frontend `HebrewSegments`: `row_unit: "chunk"` (labels, filter, tab
   "Audio chunks"), each gold segment clickable (GoldEditor with the ASR segment and the chunk
   texts of the models as plain sources). `update_gold_segment` accepts `transcription` steps.
3. Audio: `data.lesson_audio` (`prepare_audio`: the cut or the source, made once) and
   `GET .../lessons/<lesson>/audio` with HTTP Range written by hand (Starlette 0.35 `FileResponse`
   has no Range: 206 / 416, suffix ranges). Frontend: one `<audio>` per page (sticky bar), ▶ per row
   and in the gold editor plays `[start, end]` (stops at `end`, second click stops). Lessons with
   audio get it in the Hebrew-script correction view too.
4. Dashboard: nothing specific; the columns are the step metrics, so a campaign with a
   `transcription` step and a `correction` step with the same Hebrew metrics shows two tables with
   the same columns.
5. Fixed on the way (phase 3 code): a gold segment whose middle is the end of the last chunk went
   into that chunk (now: outside every chunk); the ASR segments shown to the judge
   (`asr_context`) and the input of a time unit are grouped by their middle, as the gold.
6. Tests (`bench/tests/test_transcription_review.py`, 18): chunk rows matched across models
   (`NONE` chunk), counters = metric details, judge verdicts by chunk, ASR baseline (half credit for
   transliterated words), `byte_range`, audio endpoint (200 / 206 / 416 / 404), gold edition from
   a transcription step. Checked in headless Chrome on the real lesson (chunk view, player,
   dashboard with the ASR row) and the correction view unchanged.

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
