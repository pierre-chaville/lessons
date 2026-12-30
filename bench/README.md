# BENCH – evaluating the quality of the lesson workflow steps

## Context

Several steps of the lesson workflow rely on LLMs: transcription with a multimodal model (audio →
text, see [Transcription](#transcription-multimodal)), transcript correction,
edited version and summary.
The "right" output is partly subjective and LLM calls are non-deterministic, so choosing a model or
a prompt by eye is unreliable. This bench runs these steps **locally** (never on Render) on a fixed
sample of annotated lessons, for several models and prompt versions, and compares the outputs with
deterministic metrics, an LLM judge and blind human review.

Typical questions it answers:
- Is model A better than model B on a given step, and is the difference larger than the noise?
- Did prompt V2 improve on V1?
- What does each option cost (USD, latency) for the quality it gives?

## Folder structure

```
bench/
  README.md
  PLAN_transcription.md    # implementation plan of the transcription step
  configs/                 # one YAML file per campaign
  data/
    extracts/<lesson_id>/  # 10-15 min extracts  -> correction, edition
    full/<lesson_id>/      # full lessons (1h-1h30) -> summary
  prompts/<step>/          # prompt versions, e.g. prompts/correction/standard_V1.md
  rubrics/                 # grading rubrics for the LLM judge
  metrics/                 # one module per metric
  dataset.py               # loading + validation of the lesson folders
  db.py                    # SQLite storage (results/bench.sqlite)
  gold.py                  # LLM drafts of the gold files of a lesson
  audio.py                 # audio of the lessons: validation, cut to [0, audio_end] (transcription)
  steps.py                 # adapters between the bench and the app code
  run.py                   # validation, generation with cache, budget (+ scoring)
  score.py                 # metrics computation
  judge.py                 # LLM-judge metrics: planning, cost, calls, cached judgments
  sefaria.py               # Sefaria texts (reference checks of faithfulness)
  ideas.py                 # output format of the task `ideas` (extracted ideas), shared by step, metrics and app
  synthesis.py             # faithfulness of a multi-document synthesis, from its Markdown export
  review_app/              # local FastAPI + Vue.js UI to browse the results
  results/                 # SQLite database, Sefaria cache, audio cuts (git-ignored)
```

`data/`, `prompts/`, `configs/`, `results/` and `reports/` are **not** versioned in git (root
`.gitignore`): the lessons (transcripts, audio), the prompts and the campaigns are private data
and must never reach the public repository. Keep them in a private backup of your own. Only the
code, `rubrics/` and this README are versioned.

## Datasets

Each lesson is stored in its own sub-folder of `data/extracts` (extract of 10 to 15 min) or
`data/full` (full lesson of 1h to 1h30). **The folder name is the lesson id** used everywhere
(database, reports, UI), e.g. `Midrash.Lekh_Lekha.44-22`.

Extracts are enough for correction and edition; the summary needs full lessons, because the main
idea of a lesson is built over its whole length.

### Files of a lesson folder

| File | Role | Needed in |
|---|---|---|
| `meta.yaml` | Metadata: source lesson, speaker, topic, start/end in the audio, audio quality, notes | all |
| `audio.<ext>` | Audio of the lesson, added by hand (`mp3`, `m4a`, `wav`, `ogg`, `flac`) = **input** of the transcription step. For an extract, either the extract itself or the whole lesson: only `[0, audio_end]` is used | extracts, full, when `transcription` is used |
| `initial.md` | Raw transcript (ASR) = **input** of the correction step, baseline of the transcription step | extracts (and full, optional) |
| `corrected.md` | Hand-corrected transcript = **gold** of the correction and of the transcription, and **input** of edition in `gold` mode | all |
| `edited.md` | Reference edited version, used in A/B comparison; in full lessons, **input** of the summary in `gold` mode | all |
| `edited_ideas.yaml` | Ideas expected in the edited version (for `idea_coverage`, tasks `edition` and `ideas`) | extracts (accepted in full, for `ideas`) |
| `summary.md` | Reference summary, used in A/B comparison | full |
| `summary_keypoints.yaml` | Key points expected in the summary (for `keypoint_coverage`) | full |

Transcript format (`initial.md`, `corrected.md`): one line per segment, `- [start - end] text`, e.g.

```
- [6s - 8s] le texte, on l'a fini, je pense, mais
```

`meta.yaml` example:

```yaml
lesson: Midrash 44-22
lesson_id: RtFRdTY
speaker: X                 # name(s) of the app speakers (Organization > Speakers): voice samples
                           # of the transcription; a name or a list, the first is the main speaker
course: Midrash
duration: "01:12:30"
audio_quality: good        # good | medium | poor
notes: "many Hebrew quotations"
audio_end: 842.3           # optional (transcription): seconds of audio used, [0, audio_end];
                           # default: end of the last segment of corrected.md + 1 s
```

`edited_ideas.yaml` / `summary_keypoints.yaml` format:

```yaml
- id: 1
  text: "The Name of Hashem does not appear in the Megila: Providence acts in a hidden way"
  elements:                 # optional (edited_ideas): essential elements, used by idea_coverage
    - "the Name of Hashem is absent from the Megila"
    - "Providence acts in a hidden way"
  importance: high          # high | medium | low  (weights 3 / 2 / 1)
  timestamp: 4m 04s         # optional: start of the segment where the idea is taught
- id: 2
  text: "..."
  importance: medium
  timestamp: 5m 37s
```

In `summary_keypoints.yaml`, the location is a range of paragraphs of `edited.md` instead of a
timestamp: `paragraph_start: 6`, `paragraph_end: 8` (optional). Paragraphs are the non-empty
blocks separated by blank lines, numbered from 1 (`dataset.paragraphs`); `--check` verifies that
the range exists.

### Annotation guidelines

- **corrected.md**: keep exactly the same segments and timestamps as `initial.md`; fix recognition
  errors (words, names, Hebrew terms, punctuation), never rephrase. Plain text, no markdown
  formatting (bold, titles), otherwise WER counts it as errors.
- **edited_ideas.yaml**: one atomic, self-contained, checkable idea per entry, coming from the speaker
  (not from general knowledge). Typically 10 to 25 ideas per extract. `elements` (2 to 4 per idea,
  drafted by `gold.py`) are what must be explicitly said for the idea to count as present: fixing
  them in the gold makes `idea_coverage` more stable and easier to check than letting the judge
  break each idea down at every call.
- **summary_keypoints.yaml**: only what a good summary must contain: 8 to 12 points high + medium
  and 6 to 10 points low per lesson (see `prompts/summary_keypoints`).
- To save time, ideas and key points can be drafted by an LLM and then reviewed by hand. Use a model
  that is **not** among the compared candidates, otherwise the gold inherits its wording and favours it.
- Any change to the gold files requires bumping `dataset_version` in the campaign.

### Adding a lesson

1. Create `data/extracts/<lesson_id>/` (or `data/full/`).
2. Add `meta.yaml` and `initial.md`, then `corrected.md`.
3. Add the step-specific gold files (see table above).
4. Add the lesson to the `dataset` of the campaign(s) and bump `dataset_version`.
5. For the transcription step: copy the lesson audio as `audio.<ext>` in the folder
   (the extract or the whole lesson); `--check` verifies that it covers `corrected.md`.
6. Run `python -m bench.run <config> --check` to validate the folder (missing files, format errors).

### Drafting the gold files with an LLM

`gold.py` drafts the gold files of the lessons listed in a gold config, to be **reviewed by hand**
afterwards:

```bash
python -m bench.gold --config configs/gold_v1.yaml                # plan + cost, confirm, generate
python -m bench.gold --config configs/gold_v1.yaml --dry-run      # plan + cost only
python -m bench.gold --config configs/gold_v1.yaml --steps summary --lessons Parashah.Bo
```

```yaml
dataset:                       # lessons per dataset (the dataset decides which files are generated)
  extracts:
    - data/extracts/Midrash.Lekh_Lekha.44-22
  full:
    - data/full/<lesson_id>
steps:                         # per step: prompt, model (id, provider, params), optional step params
  correction:
    prompt: prompts/correction/standard_V1.md
    model: { id: openai/gpt-6.1-sol, provider: openrouter, params: { temperature: 1.0 } }
    params: { extract_glossary: true }  # optional: new Hebrew terms -> app glossary (see correction)
  # transcription:             # instead of correction: audio.<ext> -> corrected.md (multimodal LLM)
  #   prompt: prompts/transcription/standard.md
  #   model: { id: qwen/qwen3.8-omni-flash, provider: openrouter, params: { temperature: 1.0 } }
```

The step params are those of the bench adapters: with `extract_glossary: true` on `correction`,
the new Hebrew words and expressions of the drafted corrected.md are added to the app glossary
(`auto` entries, completion task enqueued), as the app correction in native Hebrew mode; the run
prints the entries added for each lesson.

- First a plan: a matrix lesson × step (`RUN`, `exists`, `-` = not used by the dataset,
  `no input`), then the calls and estimated cost per step (same estimators as `bench.run`,
  prices from `configs/pricing.yaml`). `RUN*` = the input is generated by an earlier step of the
  same run: its cost is estimated from the closest existing file (`initial.md` for edition).
  Then a confirmation (`--yes` to skip it, `--dry-run` to stop after the plan).
- Only the steps present in `steps:` are run (e.g. keep only `correction` to review
  `corrected.md` by hand before drafting the next files); `--steps` narrows them further.
- A lesson folder listed in the config but not found is skipped with a warning.
- `transcription` drafts `corrected.md` from the audio file of the lesson (`audio.<ext>`) with the
  bench adapter (the app's multimodal transcription, one segment per ~1 min chunk, glossary rules
  applied; `extract_glossary` as for correction). It writes the same file as `correction`, so a
  config or `--steps` selection with both is refused. The audio span is `[0, audio_end]` of
  `meta.yaml`, else the **whole file** (there is no `corrected.md` yet to set it from): when the
  folder holds the whole lesson for an extract, set `audio_end` first. The plan prints the span of
  each lesson, and the estimate includes the audio tokens (`audio_tokens_per_second` and
  `audio_price` of `configs/pricing.yaml`). Only `openai` and `openrouter` providers accept audio.
  The speaker voice samples are sent with every chunk as in the bench and the app (step param
  `speakers`, default: the lesson's `speaker` of `meta.yaml`, else the app default speaker; see
  [Transcription](#transcription-multimodal)); the estimate counts them, and the run prints the
  samples sent.
  The drafted chunks are long segments: reviewing them against the audio is the point (the review
  app's ▶ plays each one), and a gold made this way favours the model that drafted it.

| Step | Input | Output | Dataset |
|---|---|---|---|
| `correction` | `initial.md` | `corrected.md` | extracts, full |
| `edition` | `corrected.md` | `edited.md` | extracts, full |
| `edited_ideas` | `corrected.md` | `edited_ideas.yaml` | extracts |
| `summary` | `edited.md` | `summary.md` | full |
| `summary_keypoints` | `edited.md` | `summary_keypoints.yaml` | full |

- Steps run in this order, through the same adapters as the bench (`steps.py`, i.e. the app code);
  a file generated by a step is the input of the next one.
- An existing output file is **never overwritten**: its step is skipped (delete the file to
  regenerate it). A step whose input is missing is skipped too.
- Only the files used by the lesson's dataset (`extracts` or `full` in `dataset:`) are generated:
  no `summary.md` for an extract.
- Options: `--steps`, `--lessons` (subsets), `--dry-run`, `--yes`, `--flex` (OpenRouter flex
  tier and flex prices, see [Budget](#budget)), `--timeout` (per LLM call,
  default 180 s for transcription, one ~1 min chunk per call, 600 s for the other steps), `--retries` (default 2), `--verbose`.
- `edited_ideas` calls the model in structured output mode (LangChain `with_structured_output`:
  list of ideas with `text`, `elements`, `importance`, `timestamp`), then numbers the ideas and
  writes them in the YAML format of the dataset. A timestamp that is not the start of a segment is
  replaced by the start of the segment containing it; timestamps not found in the transcript are
  reported. Step param `structured_output_method` (`function_calling` by default, or `json_schema`,
  `json_mode`); when the model refuses the forced tool call of the default (Claude with thinking,
  OpenAI reasoning models), the call is redone automatically with `json_schema`.
- `summary_keypoints` works the same way on `edited.md`, sent as numbered paragraphs
  (`<id> | <text>`, empty paragraphs removed): each key point has `text`, `importance`,
  `paragraph_start` and `paragraph_end` (paragraphs where it is developed, to check where it comes
  from). Out-of-range or reversed ranges are fixed and reported.

## Steps

The steps evaluated are part of the app workflow:

| Step | Dataset | Input (`gold` mode) | References | Metrics |
|---|---|---|---|---|
| `transcription` | extracts, full | `audio.<ext>` | `corrected.md` (baseline row: `initial.md`) | hebrew_identification (transliteration = half error), hebrew_script_rate, vocalized_rate, wer_french, wer_rendered, correction_judge (judge), chunk_integrity, audience_detection, audience_judge (judge) |
| `correction` | extracts | `initial.md` | `corrected.md` | Hebrew script: hebrew_identification, hebrew_script_rate, vocalized_rate, wer_french, wer_rendered, correction_judge (judge); transliterated Hebrew: wer, wer_norm, wer_fold, hebrew_term_accuracy, cer; both: edit_precision_recall, overcorrection_rate |
| `edition` | extracts | `corrected.md` | `edited_ideas.yaml`, `edited.md` | idea_coverage, faithfulness, length_ratio, hebrew_quotes_preserved, hebrew_expression_format, judge_rubric, judge_pairwise |
| `summary` | full | `edited.md` | `summary_keypoints.yaml`, `summary.md` | keypoint_coverage, faithfulness, length_words, judge_pairwise |
| `ideas` | extracts, full | `edited.md` | `edited_ideas.yaml`, else `summary_keypoints.yaml` (optional) | idea_coverage, idea_support, idea_format, judge_rubric |

### Calling the app code

Steps run **the same code as the app**. `steps.py` contains thin adapters that call the app
functions while injecting the model and the prompt of the campaign. Every adapter follows the same
contract:

```python
def correction(text: str, *, item: LessonItem, provider: str, model: str, prompt: str, params: dict,
               timeout: float) -> dict:
    # returns {"output": str | dict, "tokens_in": int, "tokens_out": int, "cost_usd": float | None, "meta": dict}
```

- `params` = model params of the campaign + step-specific params; unknown keys are rejected.
- `timeout` applies to each LLM call.
- `cost_usd` is `None` when the provider does not report it (the runner computes it from `configs/pricing.yaml`).
- Optional `audio_tokens_in`: the audio part of `tokens_in` (audio steps), priced at the audio price.
- Audio steps (`transcription`) get an empty `text`: their input is the audio file of `item`.
- `meta` holds step diagnostics stored with the generation.
- An adapter raises `StepError` when the generation must be recorded as failed (LLM error, timeout,
  truncated output). App functions often fall back to their input on error; the adapters wrap the
  LLM to detect it, so that a fallback is never scored as a real output.

The app calls LLMs through LangChain (`services.shared.llm_utils.get_llm_model`), so candidate models are
limited to the providers it supports: `openai`, `anthropic` and `openrouter` (any model available
on OpenRouter, e.g. Gemini).

`correction` runs `services.editing.correction.correct_segment_group` with the app grouping. Step params:
`segments_per_group` (default 10), `max_concurrency` (default 10), `glossary` (default `true`, as
the app: apply the glossary of the app DB after the LLM; `false` to measure the model alone). `meta`: number of LLM calls, segments changed,
`unparsed_output_lines` (lines of the model output that the app parser ignored) and glossary
replacements.

`extract_glossary: true` (default `false`) does what the app correction does in native Hebrew
mode (`services.editing.correction.add_new_hebrew_terms`): every Hebrew word or expression of the output
that is not yet in the app DB glossary is added as an `auto` entry (context: the lesson
`lesson_id` of `meta.yaml` and the segment), and the glossary completion task is enqueued (the
app worker completes the entries with the LLM). Unlike the app, the output segments are not
merged (they must stay aligned with the gold); the merge only gives each expression its context.
`meta` lists `new_glossary_entries` and `glossary_completion_task`. The param is not part of the
cache key: a cached generation is not extracted again. Warning: the Hebrew metrics read this
glossary, so each spelling a model writes becomes an entry (see "Hebrew metrics").

#### Transcription (multimodal)

Status: implemented (dataset, generation, cache, cost, metrics, review app). Plan and remaining
steps (prompts, campaign, first full run): [PLAN_transcription.md](PLAN_transcription.md).

`transcription` evaluates the multimodal transcription of the app
(`services.transcription.multimodal_transcribe`, Preferences > Transcription, mode `multimodal`): the model
listens to the audio and writes the transcript directly, Hebrew included, and **no correction
step follows** (`skip_correction`: the bench does not evaluate a correction of its output). It is
therefore compared with the same gold as `correction` (`corrected.md`), and the two steps can be
read side by side: ASR + LLM correction vs multimodal transcription.

- Input: the `audio.<ext>` file of the lesson folder, extracts and full lessons (lessons without
  audio are skipped). Input source `raw`, the default of this step whatever the campaign default;
  another value is an error. Only `[0, audio_end]` is used (`meta.yaml`, default: end of the last
  segment of `corrected.md` + 1 s): when the file is longer (whole lesson in an extract folder),
  it is cut with ffmpeg and the cut is cached in `results/audio/`. The cache key uses the hash
  of the audio file and `audio_end` (`audio:<sha256>:<audio_end>`) instead of the hash of the
  input text; the text input given to the metrics is empty.
- It runs the app code on the file: silence detection and cut into chunks of 20–80 s (target
  60 s, ffmpeg), one LLM call per chunk with the prompt + the fixed output instructions of the
  app, then the legacy glossary rules. Output = one segment per chunk with speech,
  `- [start - end] text`. Unlike the app, Hebrew segments are not merged (`merge_hebrew_segments`):
  the chunk boundaries are kept for the alignment with the gold.
- Providers: `openai` and `openrouter` only (audio input), as the app; `--check` rejects the
  others, and also reports a missing ffmpeg.
- Step params: `min_chunk_s`, `target_chunk_s`, `max_chunk_s` (defaults of the app: 20 / 60 /
  80), `max_concurrency` (default 10), `glossary` (default `true`), `extract_glossary` (default
  `false`, cache-neutral, as `correction`). `max_tokens` defaults to 8000 per chunk, as the app.
- Speaker voice samples (step param `speakers`), as the app: the samples of the app DB speakers
  (Organization > Speakers) go with every chunk, the first as the main speaker (the Rav), for the
  `<audience>` tags. Default `default`: the lesson's speaker(s) (`speaker:` of its `meta.yaml`,
  a name or a list of names), else the app default speaker (the first in display order), as a lesson without
  speakers in the app. A list of names: those speakers for every lesson (in the app display
  order); `none`: no sample. A speaker without sample is not sent. The samples sent (names and
  content hash) enter the input key of the cache, so a new or changed sample makes new
  generations; `none` (or no sample at all) keeps the key of the generations made before the
  samples existed. The estimate counts the samples' audio once per chunk; `meta.speaker_references`
  lists the names sent. `--check` reports unknown names.
  A failed chunk call (timeout, provider error) is retried alone, as in the app (5 attempts per
  chunk, its backoff): only a chunk failing every attempt fails the generation, which the bench
  then retries whole (`max_retries`, `gold.py --retries`). A truncated chunk is not retried; a
  lesson where every chunk answered `NONE` is a failure.
- `meta`: audio duration, silences, chunks, hard cuts, chunks without speech, segments, LLM calls,
  `chunk_retries` (chunk calls that failed then succeeded on a retry, first errors in
  `chunk_retry_errors`),
  audio file / cut / `audio_end`, `audio_tokens_in`, `cost_reported_by_provider`, glossary
  replacements.
- Cost: the cost reported by OpenRouter (`usage.cost`) when every chunk call reports one, else
  the tokens at the prices of `configs/pricing.yaml`, the audio tokens
  (`usage_metadata.input_token_details.audio`) at `audio_price` (see [Budget](#budget)).
- Hebrew must be written in Hebrew script (native mode, the only mode evaluated; prompts
  `prompts/transcription/*_he_*`). Metrics: the Hebrew-script metrics of `correction`
  (hebrew_identification, hebrew_script_rate, vocalized_rate, wer_french, wer_rendered,
  correction_judge) plus chunk_integrity, audience_detection and audience_judge; not the transliterated ones (wer, wer_norm, wer_fold,
  hebrew_term_accuracy, cer), nor `edit_precision_recall` / `overcorrection_rate` (they measure
  edits of a text input): `--check` rejects any other metric (`score.TASK_METRICS`).
- Default metric options of the task (`score.TASK_METRIC_DEFAULTS`, under the options written in
  the campaign, which win; stored with the scores): `align: time` for the Hebrew metrics and the
  judge, `latin_weight: 0.5` for hebrew_identification, `task: transcription` for the judge.
- A right Hebrew word written in Latin script (`latin_correct`) is a **half error**: option
  `latin_weight` of hebrew_identification (default 1 = counted right, as in `correction`; 0.5 for
  the `transcription` task), value = (exact + spelling_variant + prefix_variant + latin_weight ×
  latin_correct) / Hebrew words of the gold. hebrew_script_rate reports the compliance on its own.
- Since the output segments are chunks, not the ASR segments of `corrected.md`, the gold segments
  are grouped by time into the output chunks (option `align: time`, `metrics/text.time_units`: a
  gold segment goes to the chunk containing its middle; gold segments outside every chunk, i.e. a
  chunk answered `NONE` or not transcribed, form their own units with an empty output): the
  per-unit analyses (Hebrew words, French words, judge) then work on chunks. Detail `alignment`:
  `segment`, `time` or `null` (whole text, when the output is not a transcript). A gold segment
  straddling a chunk boundary goes whole to one side, which costs a few word errors at that
  boundary; on the 3 `-MMO` lessons the gold segments last ~2 s and 1–7 per lesson straddle a
  planned chunk boundary.
- **chunk_integrity** (`metrics/chunk_integrity.py`): the failure modes of a multimodal model are
  per chunk (chunk skipped or answered `NONE` while the gold has speech, text summarized or
  translated, repetition loop, invented text), and the word rates dilute them over the lesson. Per
  unit (same time units), the words are aligned (Hebrew without points nor inner vowel letters,
  Latin folded) and a word is matched when kept as is: `lost` = gold words not matched / gold
  words, `extra` = output words not matched / output words. A unit fails for `no_output`,
  `no_gold` (text where the gold has none), `lost` > `max_lost`, `extra` > `max_extra` (default
  0.3 each; both together: rewritten or translated) or `loop` (an n-gram, n ≤ 10, repeated at
  least `loop_repeats` = 3 times in a row over at least `loop_min_words` = 12 words, more than in
  the gold). Value = share of the units without failure (units under `min_words` = 5 words on both
  sides not counted); details: `failing`, a count per cause, `lost_words` / `extra_words` over the
  whole text, and `failing_units` (time range, word counts, ratios, causes, the loop).
- **Audience** (`<audience>...</audience>`, the voices other than the Rav, in the output and in
  `corrected.md`; a gold segment tagged `[audience]` counts as wrapped whole): every other metric
  and correction_judge drop the tags and score the words as the others (`text.strip_audience_tags`,
  also in the tokens of `metrics/hebrew.py`, so the review app colors ignore them too). Who speaks
  is scored apart (`metrics/audience.py`): per unit (`align: time`), the words of the gold and the
  output are aligned as chunk_integrity, and each aligned pair (kept or replaced one by one) is
  compared; words lost or added are transcription errors, not audience mistakes. Tags not
  balanced are read as the app display does: an opening tag never closed runs to the end of the
  chunk, a closing tag never opened starts at the previous tag.
  - **audience_detection**: value = F1 of the audience words (2 tp / (2 tp + fp + fn), None when
    neither text has any, 0 when only the output has some); `precision`, `recall`;
    `missed_interventions` (gold runs of audience words with less than half of their aligned
    words marked audience in the output), `false_interventions` (the reverse: the Rav marked as
    audience); `mistakes` lists every run of words given to the wrong speaker, `missed` / `false`,
    `boundary` when next to words both give to the audience (the intervention is found, not its
    limits).
  - **audience_judge** (judge): those mistakes (runs of at least `min_words` aligned words, default
    1), grouped by audio chunk with the gold and the output tags kept and `context_segments`
    (default 2) gold segments before and after, one call per lesson × model (`batch_size`, default
    60). For each, `severity` 0 none (backchannel, a word at a limit) / 1 minor (author obvious
    from the context) / 2 significant (exchange confusing, still recoverable) / 3 critical (an
    audience statement, typically a wrong answer the Rav corrects, presented as his teaching, or
    his teaching given to the audience), `who_is_right` (`gold` / `model` / `both_acceptable` /
    `unsure`) and an explanation. Value = sum of the severities of the model errors (gold right or
    unsure) per 1,000 gold words; `critical`, `significant` (numbers of mistakes), `gold_suspects`
    (tags to fix in corrected.md), every verdict in the details.
  - correction_judge judgments made on a gold with audience tags before the tags were dropped are
    made again (the tags enter its signature).
- correction_judge: the discrepancies are grouped by audio chunk (block `### Audio chunk [25s -
  1m 20s]` with the gold segments of the chunk, the output of the chunk, `context_segments` gold
  segments before and after); the prompt says the text was transcribed by a multimodal model from
  the audio, and there is no raw transcription. Option `asr_context` (default false, so as not to
  bias the judge towards the ASR): show the ASR transcript (`initial.md`) of the same time span
  as a hint; `initial.md` then enters the judgment signature.
- Grey baseline row: "ASR (initial.md)", the raw transcript scored with the same metrics and
  options (judge excepted; lessons without `initial.md` left out). It only means something when
  `initial.md` is the raw ASR transcript and `corrected.md` its human correction.
- Review app, lesson page, tab **Audio chunks**: one row per audio chunk (the units of the
  metrics: the gold segments whose middle falls in the chunk), columns ASR (`initial.md`
  segments of the same span, by their middle too, differences with the gold in gray), gold,
  models; same colors, counters and before / after judge toggle as the correction (the counters
  equal the metric details). Rows are matched across models by their gold segments: a chunk a
  model answered `NONE` is "no text for this chunk" in that model's column; a model that cut the
  audio elsewhere (other chunk params) shows "cut into other chunks" and has its own rows. Each
  gold segment of a chunk is editable on its own (click it: `corrected.md`, as for the
  correction). An audio player (sticky at the top) plays the audio the step used (the cut, or
  the source): ▶ on a row plays its span, ▶ in the gold editor plays the segment being edited;
  click again to stop. The audio is served by `.../lessons/<lesson>/audio` with HTTP Range
  (seeking), read-only.
- `pipeline` mode: `edition` can start from it with `from_step: transcription`, for the
  end-to-end audio → edited version evaluation (and, on full lessons, `summary` after it).
  `correction` cannot (`--check` error): a multimodal transcription is not corrected.

Caveat: `corrected.md` was made by correcting the ASR transcript. Words the ASR dropped may be
missing from the gold, and the model is then penalized for hearing them: check the
`correction_judge` gold suspects (`who_is_right: model`) by listening to the chunk in the review app.

`edition` runs `services.editing.edition.edit_segment_group_with_retry` on groups of segments built as in
the app (by word count), then the app paragraph post-processing (oversized paragraphs split). The
output is markdown. Step params: `words_per_group` (default 1000, as the app worker),
`max_concurrency` (default 10), `glossary` (default `true`: applied to the output, as the app).
`meta`: LLM calls, groups, `paragraph_retries` (extra call made by the app when a paragraph is too
long), paragraphs, glossary replacements.

`summary` runs `services.editing.summary.generate_summary_with_retry` (input label "Edited Text", as the
app). In the app, the summary is made from the **edited** transcript, so its input is `edited.md`
in `gold` mode and the output of `edition` in `pipeline` mode (`edited.md` is therefore required
in full lessons). `max_tokens` defaults to 1200, as the app. Step params: `glossary` (default
`true`: applied to the input and the output, as the app). `meta`: LLM calls, `input_kind`
(`transcript` or `text`), glossary replacements.

The glossary is read from the app DB once per run. Its content is not in the cache key: when the
glossary changes, bump the step `version` (or `VERSIONS` in `steps.py`) to regenerate.

The retries inside the app functions are disabled (`max_retries=1`): the bench retries whole calls
itself (`defaults.max_retries`). Transcription is the exception: its chunks are retried one by one
(see above), so a timeout on one chunk does not send the whole audio again.

By convention, step `correction` calls `steps.correction`. A step can override this with
`function:` (e.g. to point directly to an app function) and declare a `version:` that must be bumped
whenever the code of the step changes (see Cache).

To compare two **implementations** of the same step (e.g. one-shot vs chunked correction), declare
two steps with different names and the same `task:` – they share the dataset, input and metrics:

```yaml
correction_chunked:
  task: correction
  function: steps.correction_chunked
```

#### Ideas (first step of the multi-document synthesis)

`ideas` extracts the ideas of a lesson from its **edited** text, with the prompt builder, the output
schema and the checks of the app (`services.lesson_ideas`): what is scored is what the app would
save. Its input is `edited.md` in `gold` mode, or the output of an `edition` step in `pipeline` mode
(`raw` is refused). The prompt file is the text of *Configuration > ideas*; the types are given
by the required step param `idea_types`, a file whose content is part of the cache key:

```yaml
steps:
  ideas:
    prompts: [prompts/ideas/standard_he_V1.md, prompts/ideas/standard_V1.md]
    params: { idea_types: prompts/ideas/idea_types_V1.yaml }
    models: [gpt-6.1-sol, gpt-6-luna]
    metrics:
      - idea_coverage
      - idea_support
      - idea_format
      - judge_rubric: { rubric: rubrics/ideas_quality.yaml }
```

To compare two lists of types, use two steps with `task: ideas` and a different `idea_types`.

The expected ideas are optional: without `edited_ideas.yaml` nor `summary_keypoints.yaml`,
`idea_coverage` has no value and the other metrics still apply, so any edited lesson can be used.
Prefer full lessons, which is what the app processes: the prompt asks for 10 to 20 ideas per lesson,
too many for an extract of 1200 words. `edited_ideas.yaml` is drafted from `corrected.md`: check that
its ideas are still in `edited.md`, otherwise every model misses them.

### Input source

- `raw`: the step starts from `initial.md` (correction), or from `audio.<ext>` (transcription:
  always `raw`).
- `gold` (default): the step starts from the hand-corrected `corrected.md`. Each step is then
  evaluated **independently**, without errors propagating from the previous step.
- `pipeline`: the step starts from the output of the previous step of the campaign, or of the
  step named in `from_step:` (same lesson and model, first prompt, first repeat). Used for
  end-to-end evaluation, after the step-by-step evaluation. Steps run in campaign order; a call
  whose input was not generated (failed call) is skipped.

Step-specific parameters (e.g. `segments_per_group` for correction) go in the step `params:`;
they are merged over the model `params`.

## Campaigns

A campaign is a YAML file in `configs/` defining:
- the dataset (list of lesson folders) and its version;
- the candidate models (short alias → model id + provider + parameters);
- for each step: prompts, models, input source, repeats and metrics;
- the judge (model + provider + parameters), the cost budget and the report options;
- optionally a [global score](#global-score) ranking the candidates of a step.

`provider` is one of the providers of the app: `openai`, `anthropic` or `openrouter`. The model id
is sent as is to that provider: `gpt-5.4` with `openai`, `openai/gpt-5.4` with `openrouter`.

```yaml
models:
  gpt-5.4:
    id: openai/gpt-5.4
    provider: openrouter
    params: { temperature: 0.2, max_tokens: 8000 }
```

Each model must have a unique alias, and steps, baselines and pairwise comparisons always refer
to **aliases**.

Prices are not in the campaigns: they are maintained in a single file, `configs/pricing.yaml`,
shared by all campaigns (see Budget).

One campaign = one file (e.g. `campaign-2026-11_models.yaml`,
`campaign-2026-12_summary_prompts.yaml`), never reused for another campaign, so that every
result can be traced back to its exact configuration (each run also stores the config hash).
Campaign files are private and not in git (see [Folder structure](#folder-structure)).

## Prompts

Prompts are stored in `prompts/<step>/<name>_V<n>.md`. A campaign can test several prompts for the
same step. Never edit a prompt that has already been used in a campaign: create a new version.
(The cache relies on the prompt content, so an edited prompt is re-run anyway, but the history
becomes unreadable.)

## Metrics

### Deterministic metrics

- **wer** – word error rate between the model output and `corrected.md`. Texts are normalized first
  (timestamps removed, lowercase, punctuation and apostrophes normalized, whitespace collapsed).
  Computed on the whole extract, and also per segment when the output keeps the same segments
  (timestamps are used for the alignment). Aggregated as total errors / total words, not as a mean
  of segment WERs.
- **wer_norm** – same as wer, but accents, Hebrew vowel points and apostrophes / hyphens inside
  words are also ignored (`Sinaï` = `Sinai`, `ha-Nahar` = `HaNahar`, `'Hazal` = `Hazal`).
- **wer_fold** – same as wer_norm, plus each word goes through `fold()` (`metrics/text.py`), which
  merges the usual transliteration variants (`Parashah` = `parasha`, `passouq` = `pasuk`,
  `Shabbath` = `shabat`). The gap wer → wer_norm → wer_fold shows how much of the WER comes
  from spelling variants of Hebrew words rather than real errors.
- **hebrew_term_accuracy** – share of the Hebrew terms of `corrected.md` that the output spells
  right, transliteration variants allowed (folded words, as wer_fold). Terms = words unknown to
  the French dictionary of pyspellchecker, after removing French elisions (`d'emounah` →
  `emounah`); hyphenated words are terms when one part is unknown (`ou-neqevah`, not
  `moment-là`). Words with digits, roman numerals, `etc` and `ok` are ignored; option
  `exclude: [...]` adds words to treat as French (inflected forms or names missing from the
  dictionary). The folded words of `corrected.md` and of the output are aligned: a term is right
  when it is aligned with the same folded word. Details: the most frequent errors
  (`guehinnom -> guéhinam (×3)`, `∅` = word missing).
- **cer** – same at character level (less sensitive to word splitting, useful for Hebrew terms).

#### Correction with Hebrew in Hebrew script (three levels)

When the correction prompt writes the Hebrew words in Hebrew script (`prompts/correction/standard_he_*`),
wer / wer_fold mix three different questions. They are measured separately (`metrics/hebrew.py`):

| Level | Compared | Question | Metrics |
|---|---|---|---|
| A. Hebrew identification | each Hebrew word of `corrected.md`, aligned by segment, with its counterpart in the output | did the model recognize the right Hebrew word? | hebrew_identification, hebrew_script_rate, vocalized_rate |
| B. French text | the texts with each Hebrew passage replaced by a `⟨HE⟩` token | is the French correction right (agreements, capitalization, wording)? | wer_french |
| C. Final rendering | both texts rendered through the glossary as the app displays them | is the text shown to the reader right? | wer_rendered (replaces wer / wer_fold) |

Keys of a Hebrew word: `he_key` (no points nor cantillation, standard geresh / gershayim:
מִצְוֹת ≠ מִצְווֹת) and `he_skeleton` (he_key without the inner ו / י: both give מצת, הַלֻּחֹת and
הַלּוּחוֹת give הלחת). Two words are the same when they have the same he_key, the same entry of the
app glossary (Hebrew-keyed, looked up as the app does: exact key, then consonants) or - only when
they are not both in the glossary - the same skeleton. ה׳ = השם and אלקים = אלהים (abbreviation,
substitute spelling). A Latin word is compared with a Hebrew word through the glossary
transliterations (translit and aliases, folded), else phonetically (same consonant classes, vowels
and gutturals ignored: `Pessaḥ` = פֶּסַח). `fold()` handles the scholarly letters (`ḥ` → h, `š` →
sh, `ʿ` `ʾ` `‘` removed).

- **hebrew_identification** (A) – each Hebrew word of the gold gets a category: `exact` (same
  he_key), `spelling_variant` (same glossary entry or skeleton), `unvocalized` (right word without
  vowel points: no transliteration possible; abbreviations excepted), `form_variant` (same stem, another
  ending: singular / plural, not identified), `prefix_variant` (same word,
  different prefix ו ה ב כ ל מ ש: עֹמֶר / הָעֹמֶר), `latin_correct` (right transliteration in Latin
  script), `latin_uncorrected` (Latin word left as in `initial.md`: `Amalek`, `Amara`),
  `wrong_word`, `missing`. Counterparts are found in the word alignment of the segment (a block of
  differences is searched for the best counterpart; a French word of the sentence is never one).
  Value = (exact + spelling_variant + prefix_variant + latin_weight × latin_correct) / Hebrew
  words of the gold (option `latin_weight`, 0–1, default 1; 0.5 for the `transcription` task).
  Details: count per category, `top_differences` (`הַשֵּׁם → ה' [spelling_variant] (×6)`). Replaces
  hebrew_term_accuracy.
- **hebrew_script_rate** (A) – share of the gold Hebrew words (with a counterpart) written in
  Hebrew script by the output: compliance with the prompt, whatever the word.
- **vocalized_rate** (A) – share of the Hebrew-script counterparts of vocalized gold words that have
  vowel points (the transliteration needs them); abbreviations are left out.
- **wer_french** (B) – WER of the French words: Hebrew passages and the Latin words standing for a
  gold Hebrew word (level A) are one `⟨HE⟩` token each. Accents count; case does not (French
  words compared in lowercase, a case difference is `minor`; option `case_sensitive: true` to count
  it); punctuation does not; two words that differ by one letter are a harmless `french_variant`, not an
  error (option `one_letter_variants`, default true; note it also hides one-letter agreements such
  as `reçues` / `reçus`), `2` = `deux`. Detail `large_edits`:
  insertions and replacements of more than 3 words (rewritten passages), listed in
  `large_edit_examples`; the other errors in `top_errors` (`reçues → reçus`).
- **wer_rendered** (C) – WER of the rendered texts: in the gold and in the output, each Hebrew
  expression found in the glossary is replaced by its display form (option `primary`: `translit`
  by default, `vocalized`, `unvocalized`; long quotations stay in Hebrew unless
  `quotations_in_hebrew: false`), other Hebrew words stay as written; then words are compared as
  wer_fold (Hebrew without points), and a Latin word facing a Hebrew word with the same consonants
  is not an error. Mirrors the frontend `renderHebrewTerms` (supplementary forms in parentheses are
  not rendered).
- Option `align` of these metrics and of correction_judge: `segment` (default; by segment when the
  output keeps the segments of `corrected.md`, else the whole text) or `time` (by audio chunk, see
  [Transcription](#transcription-multimodal); the default for the `transcription` task).
- These metrics read the Hebrew glossary of the app DB at scoring time (option `glossary: false` to
  do without): rescore after adding glossary entries. `glossary_entries` (and, for wer_rendered,
  `glossary_matches_gold` / `glossary_matches_output`) are stored in the details.
- **edit_precision_recall** – compares the edits made by the model (word diff `initial → output`)
  with the expected edits (diff `initial → corrected`). Precision = share of the model edits that are
  correct; recall = share of the expected edits made by the model; F1.
- **overcorrection_rate** – share of words that were already correct (unchanged between `initial`
  and `corrected`) but modified by the model.

Details of the correction metrics (`metrics/wer.py`, `cer.py`, `edit_precision_recall.py`,
`overcorrection_rate.py`):
- Normalization: speaker tags (`[audience]`) removed, lowercase, apostrophes unified, punctuation
  removed; apostrophes and hyphens inside words are kept (`l'a`, `ha-Nahar`, `'Hazal`), Hebrew
  keeps its vowel points (wer_norm / wer_fold go further, see above). Option `strict: true`
  compares raw words (case and punctuation count); it only applies to wer and cer.
- An **edit** is a maximal run of changed words in the word diff; a model edit is correct only if
  the gold has the same edit (same words replaced by the same words). F1 = 2 × correct /
  (model edits + expected edits); precision / recall are `None` when there is no model / expected
  edit. Words inserted by the model lower the edit precision but not the overcorrection rate.
- The diffs are done segment by segment when the transcripts keep the same timestamps, otherwise
  on the whole text (`segment_aligned` in the details).
- Each result has a `value` and `details` (error counts, worst segments, missed / wrong edits...).

Tests: `python -m pytest bench/tests` (hand-made examples with known results).
- **length_ratio** (edition) – number of words of the output / number of words of the input,
  checked against a range: options `min`, `max`; detail `in_range` (1 / 0, shown as the share of
  calls in range).
- **idea_format** (ideas) – share of the extracted ideas with a type of the list and a verbatim found in
  the cited paragraphs, the ideas the app refuses to save counting as incorrect. Other columns:
  `ideas`, `length_ok` (number of sentences asked for the type), `paragraphs_cited` (share of the
  paragraphs of the lesson cited by at least one idea), `dropped_ideas`.
- **length_words** (summary) – number of words of the output versus a `target` with a relative
  `tolerance` (default 0.2 = ± 20 %); details `deviation`, `abs_deviation`, `in_range`.
- **hebrew_quotes_preserved** – share of the Hebrew of the input found in the output, each distinct
  item counted once: Hebrew-script spans (vowel points ignored, fuzzy match with rapidfuzz
  `partial_ratio` ≥ `threshold`, default 85) and transliterated terms of the app glossary present
  in the input (found if the output has the standard form or a variation; case, hyphens and
  apostrophes ignored, so `Beit ha-Miqdash` contains `HaMiqdash`). Options: `glossary` (default
  `true`: read the glossary from the app DB at scoring time), `terms` (extra terms), `threshold`.
  `None` when the input contains neither.
- **hebrew_expression_format** (edition) – rule 2 of the edition prompt: share of the Hebrew
  expressions of several words written at least once as Hebrew + transliteration + translation,
  `וְאָהַבְתָּ לְרֵעֲךָ כָּמוֹךָ (*Ve'ahavta lere'akha kamokha*, "tu aimeras ton prochain comme toi-même")`.
  Expressions, on the output only: runs of ≥ `min_words` (default 2) words not in the French
  dictionary (pyspellchecker), italic transliterations whose words are mostly not French, and
  Hebrew script; grouped by transliteration (case, accents, apostrophes, hyphens ignored). An
  expression complies when one occurrence is in full form or is part of one (a word group of a
  verse quoted in full). Non-italic runs of capitalized words (names) only count as occurrences of
  an expression found elsewhere; patronymics (`ben`, `bar`) are skipped. A quoted translation just
  after the parenthesis (`(*Lo tov…*), « Il n'est pas bien… »`) is accepted unless `strict: true`.
  Details: `first_occurrence_rate` (full form at the first occurrence), problems `no_translation`,
  `no_hebrew`, `no_transliteration`, `items`. Options: `min_words`, `ignore` (expressions to skip,
  e.g. names), `require_first` (comply only with the full form at the first occurrence), `strict`.
  The review app has a "Hebrew expressions" tab with the expressions highlighted in the output.
- Words are counted on the text only: timestamps, speaker tags, markdown symbols and punctuation
  are not words. In the review app, length values have no "best" direction; the grey row
  "reference (edited.md / summary.md)" gives the scores of the hand-made reference.
- Metric options are checked by `--check` (e.g. `length_words` without `target`).
- **format_valid** – the output respects the expected format (segments/timestamps for correction).

### LLM-based metrics

The judge is an LLM, configured in the campaign (`judge`). Rules: temperature 0, structured JSON
output, a model from a different family than the candidates when possible.

- **idea_coverage** (edition) – for each idea of `edited_ideas.yaml`, the judge gives the status of
  each essential element (`present` / `implicit` / `distorted` / `missing`; the `elements` of the
  gold when given, else its own breakdown), the verdict, `missing` (one sentence on what is
  missing, implied or distorted, for partial / absent) and `quotes` (one or several exact passages
  of the output). Rule: present = all essential elements explicitly stated; partial = at least one
  essential element missing, only implied or distorted; absent = the idea is no longer
  recognizable. Score = Σ(weight × value) / Σ(weight), with present = 1, partial = 0.5, absent = 0
  and weights high = 3, medium = 2, low = 1. The distribution present / partial / absent
  (`present_rate`, `partial_rate`, `absent_rate`) is shown per model: when every model has ≥ 95 %
  present, the metric is saturated (the app warns). For calibration, review first the
  present-vs-partial cases (Ideas tab, "only ideas not present for some model").
- **correction_judge** (correction in Hebrew script) – judges the discrepancies, not the whole
  text. Deterministic filtering first: only the red and purple discrepancies of the segment view
  (`wrong_word`, `latin_uncorrected`, `missing`, `french_error`, `drift`) are sent; variants, word
  forms, Latin script of the right word, vowel points and minor differences never are. A missing
  Hebrew passage replaced by French words is one discrepancy. One call per lesson × model (batches
  of `batch_size` discrepancies, default 80, a segment never split), the discrepancies grouped by
  segment with the raw transcription, the gold (and its `<d>` doubts), the output and
  `context_segments` (default 2) gold segments before and after. For each discrepancy the judge
  gives its impact on the edited version: `severity` 0 none (form only) / 1 minor (grammar, the
  edition fixes it) / 2 significant (information lost or unclear, recoverable from context) /
  3 critical (meaning altered: other concept, source or person, made-up content),
  `recoverable_from_context`, `who_is_right` (`gold` / `model` / `both_acceptable` / `unsure`) and
  an explanation. A discrepancy is a model error when the gold is right or the judge is unsure;
  `model` makes it a gold suspect, `both_acceptable` is not an error. Rates per 1,000 gold words:
  value = `weighted_error_score` (sum of the severities of the model errors), `critical_errors`,
  `significant_errors`; `unrecoverable_rate` (share of the model errors not recoverable from
  context); `gold_suspects` (listed in `gold_suspect_list`: the gold review queue). Details also
  hold every verdict (most severe first). A new judgment is made when the output, corrected.md or
  a judge option changes (not when the app glossary changes). Options: `context_segments`,
  `batch_size`, and `glossary`, `case_sensitive`, `one_letter_variants`, `align` as wer_french;
  for a multimodal transcription `task: transcription` (set by default) and `asr_context` (see
  [Transcription](#transcription-multimodal)).
- **keypoint_coverage** (summary) – same principle with `summary_keypoints.yaml`.
- **idea_coverage** also applies to the task `ideas`: the expected ideas are looked for in the titles
  and summaries of the extracted ideas (not in their verbatims).
- **idea_support** (ideas) – are the title and the summary of each extracted idea said in the
  paragraphs it cites? `supported` = 1, `misplaced` (said in the lesson, but not or only partly in the
  cited paragraphs) = 0.5, `extrapolation` / `contradicted` / `invented` = 0. The quote given by the
  judge is searched in the paragraphs by code, which can turn `supported` into `misplaced` or
  `unverified` (0). `type_accuracy` (is the type acceptable?) comes from the same call and
  does not change the value. Options: `ideas_per_call` (20), `evidence_threshold` (85).
- **faithfulness** (edition, summary) – checks that what is written comes from the lesson:
  1. the judge splits the output into atomic claims (always the same judge model, so that all
     candidates are split the same way);
  2. each claim is checked against the step input (`corrected.md`), with a quote as evidence:
     `supported`, `external_addition` (possibly true but not said in the lesson), `extrapolation`,
     `misattribution` (e.g. Rashi instead of Ramban), `contradicted`.

  The judge reports findings, the campaign decides what is penalized (see below).
- **judge_rubric** – style grade on the criteria of a rubric file (`judge_rubric: { rubric:
  rubrics/edition_style.yaml }`). Rubric: `scale` (at most 1 to 5), `criteria` with `id`,
  `weight`, `definition` and either `anchors` (concrete descriptions of 1, 3 and 5: the judge writes
  a justification citing the output, then the score) or `checks` (yes/no questions with
  `expected: yes|no`, more reliable for what can be checked, e.g. remaining hesitations of the
  spoken language; score = share of checks passed, 1 to 5). Judge output:
  `[{"criterion": "structure", "justification": "…", "score": 4}, …]` plus the check answers with
  an evidence excerpt. The prompt counters the usual biases: grades clustered on 4 (use the whole
  scale, the top score only when its anchor fully describes the text) and the length bias (a longer
  text does not deserve a better score). The transcript is given to recognize the speaker's voice
  (`with_source: false` to omit it). Value = weighted mean of the criteria; details: one score per
  criterion (one column each in the app), `failed_checks`, `length_ratio`. The app warns when ≥ 70 %
  of the judge scores share one value, and when the grade follows the length (Spearman ρ ≥ 0.7
  between grade and `length_ratio` over ≥ 5 outputs). Editing the rubric file invalidates the
  stored judgments. Lesson page: "Style" tab (criteria × models, justifications, checks).
- **judge_pairwise** – the judge compares two outputs of the same lesson (candidate vs `baseline`
  model, and optionally vs the reference `edited.md` / `summary.md`) and returns A, B or tie. Each
  pair is judged in both orders (`swap_order`) to cancel the position bias. Results are aggregated
  as win rates and a Bradley-Terry ranking.

**Evidence check**: every quote given by the judge (`present`, `supported`) is verified by code
(fuzzy match) against the text it refers to. A verdict whose evidence cannot be found is rejected.

Implemented: `idea_coverage` and `faithfulness` (`bench/judge.py`, `metrics/idea_coverage.py`,
`metrics/faithfulness.py`):
- the judge is the campaign `judge` section (`model`, `provider`, `params`, optional `timeout_s`,
  default 10 min, and `max_retries`); `--flex` applies to it too. For OpenAI and OpenRouter the
  structured output uses `response_format` (`structured_output_method: json_schema`, overridable
  in `params`), as OpenAI reasoning models refuse function tools; some reasoning models (e.g.
  gpt-6-luna) only accept `temperature: 1`;
- idea_coverage: one call per output; the rule is applied again by code: a `present` / `partial`
  idea none of whose quotes is found in the output counts as `absent` (`rejected_evidence`), an idea
  without verdict too (`missing_verdicts`), a `present` idea with an element that is not present
  counts as `partial` (`downgraded`); a change of the ideas (text or elements) invalidates the
  stored judgment;
- faithfulness, details below;
- options of both: `evidence_threshold` (fuzzy match score 0–100,   default 85; accents, case,
  quotes, markdown and Hebrew vowel points / cantillation / maqaf are ignored on both sides; quotes
  shortened with "..." are matched piece by piece);
- **judgments are cached, scores are not**: the raw findings of the judge (`judgment` in the score
  details) are reused while the output, the metric `VERSION`, the options that change the judgment
  (`claims_per_call`, `verify_references`) and the judge (model, provider, params) are the same.
  At every scoring phase the stored judgments are scored again with the current options (no call),
  so changing the scoring options (`penalize`, `report_only`, `evidence_threshold`) costs nothing.
  The judge tokens and cost are stored in the score details; the review app shows, per generation,
  the ideas not fully covered and the claims not supported, with the judge quotes;

**faithfulness** in detail:

1. split (1 call): atomic claims, each with `output_quote`, the exact excerpt of the output;
2. check (1 call per `claims_per_call` claims, default 30), against the plain text of the input
   (timestamps removed). For each claim: `verdict`, `subtype`, `source_quote` (closest passage of
   the transcript, **also for negative verdicts**; null = the judge found nothing related),
   `explanation` (one sentence in French on what differs), `severity` (minor / major), `believes`
   (when an attribution differs: is the Rav or the output right, in the judge's opinion) and
   `reference` (precise reference cited by the claim, Sefaria format);
3. references (`verify_references`, default true): for the added references / quotes and the
   misattributions, the reference is fetched from Sefaria (`bench/sefaria.py`, cached in
   `results/sefaria_cache.json`) and 1 call checks that its text matches what the output says.

Code then locates `output_quote` in the output (highlighted in the review app) and `source_quote`
in the transcript (`source_time` = timestamps of the segments), and classifies each claim:

| Category | Verdict / subtype | Example |
|---|---|---|
| `supported` | supported, source quote found | |
| `unverified` | supported, but the source quote is not in the transcript | |
| `reference_added` | external_addition | the Rav alludes to a verse, the output adds "(Tehilim 66, 12)" |
| `quote_added` | external_addition | the output adds the text of a verse the Rav only alludes to |
| `content_added` | external_addition | an idea, explanation or commentator not in the lesson |
| `speaker_corrected` | misattribution | the output corrects the Rav's attribution (verified on Sefaria when a reference is cited) |
| `model_error` | misattribution | the output wrongly attributes what the Rav attributed correctly |
| `wrong_reference` | any, reference checked | the cited reference does not exist on Sefaria or does not contain what the output says (always major) |
| `extrapolation`, `contradicted` | same | |
| `missing` | no verdict from the judge | |

The judge's opinion on who is right (`believes`) is not trusted alone: when the reference is
verified on Sefaria, the misattribution is `speaker_corrected`, when it fails, `wrong_reference`.
An accurate added reference is an improvement, a wrong one one of the most serious errors.

Value = 1 − penalized claims / claims. The policy is in the campaign:

```yaml
- faithfulness:
    penalize: [content_added, model_error, wrong_reference, contradicted, extrapolation]
    report_only: [reference_added, quote_added, speaker_corrected]
```

Categories not in `penalize` are reported only (`report_only` is checked but optional; default
`penalize`: content_added, model_error, wrong_reference, contradicted, extrapolation, unverified).
Details: `claims`, `penalized`, `reported`, `major`, a count per category, the `issues` (all fields
above, penalized and most serious first) and the `highlights` of the output.
- the judge estimate is shown with the generation plan (outputs not generated yet are estimated
  from the reference) and accepted with the same confirmation; `--only score` shows its own
  estimate and asks for confirmation. Judge metrics are not computed on the grey reference row.

**Judge calibration**: `data/human_labels_v1.jsonl` contains ~50 judgments made by hand (coverage,
claims, pairwise). The agreement between the judge and the human labels is computed and reported;
below ~80 % the rubric or the definitions must be clarified before trusting the judge.

### Cost and operational metrics

For every call: input/output tokens, cost (USD), latency, errors (timeouts, invalid output,
truncation).

### Global score

A campaign can rank the candidates of a step with one number: `global_score`, at the top level
(applies to every step that has all its columns) or under a step (wins over the top level). It is
computed by the review app from the table values (nothing stored, so changing weights costs
nothing) and shown as the first row of the step tables and the default metric of the lesson matrix.

```yaml
global_score:
  version: 1                  # shown in the column title, bump it when the definition changes
  components:
    correction_judge_impact: {weight: 0.40, metric: correction_judge, scale: {best: 0, worst: 50}}
    hebrew_identification:   {weight: 0.20}
    wer_french:              {weight: 0.15}
    lost_words:              {weight: 0.15}   # detail of chunk_integrity
    audience_detection:      {weight: 0.10}
  gates:
    chunk_failing:      {metric: chunk_integrity.failing, max: 0}
    hebrew_script_rate: {min: 0.98}
```

- A component or gate names a column of the step table: `metric` (its value), `metric.detail`, or
  `detail` alone when a single metric of the step reports it; `metric:` names the column when the
  key is only a label. Only the columns of the table (metric values and REPORT_DETAILS) can be used.
- Each component is normalized to [0, 1], 1 = best, values beyond the scale clipped: `scale:
  {best, worst}` (or `[best, worst]`), required for a column that is not a percentage (e.g.
  correction_judge, in severity points per 1,000 words); a percentage defaults to its natural
  range (a narrower scale, e.g. `{best: 0, worst: 0.3}` for wer_french, spreads the candidates more).
- Score = weighted mean of the components; weights are relative (divided by their sum). A
  component without value (audience_detection on a lesson without audience, a judge not run yet,
  the judge on the ASR row) is left out and the others re-weighted: the score is flagged `*`.
- Gates check the raw value of a column (`min` / `max`, in the stored unit: 0.98 for 98 %, a count
  for `failing`). A candidate failing one keeps its score but is flagged `✗` (hover: which gate) and
  is never highlighted as the best. The summary checks the means over lessons (so `failing ≤ 0`
  fails as soon as one lesson has a failing chunk), the lesson matrix the values of the lesson.
- `--check` validates the definition: unknown column, missing scale, bad weight or bounds are
  errors; a top-level definition that does not apply to a step is a warning (an error if it
  applies to none).

## Repeats

LLM outputs vary between two identical calls, even at temperature 0. `repeats` (campaign default or
per step) runs each combination several times in order to:
- check that a difference between models is larger than the variation of a model with itself;
- measure the stability of each model (a stable model is preferable at equal mean score);
- detect intermittent failures (invalid output, truncation, invented content).

Scores are averaged over repeats, then over lessons; the spread between repeats is reported as the
instability. Start with 2 repeats; switch to 1 for steps that prove stable. With a fixed budget,
more lessons is usually better than more repeats.

## Cache

Every call is identified by a key: lesson id + step + function + step `version` + provider + model id +
parameters + **prompt content** + **input content** + repeat index. A call whose key already has a
successful result in the database is never re-run; failed calls are retried at the next launch.

Consequences:
- adding a model or a prompt to a campaign only runs the new combinations;
- an interrupted campaign resumes where it stopped;
- metrics can be added or fixed and re-computed on existing outputs without any new LLM call;
- **changing the code of a step does not invalidate the cache by itself: bump its `version`.**

## Runs and database

A run is one launch of a campaign. Everything is stored in `results/bench.sqlite` (SQLite in WAL
mode, so that the review UI can stay open during a run):

| Table | Content |
|---|---|
| `runs` | one row per launch: campaign, config hash, dataset version, git commit, date |
| `generations` | one row per LLM call of a step: lesson, step, model, prompt, repeat, output, tokens, cost, latency, error |
| `scores` | one row per (generation, metric): value + details (JSON) + judge model |
| `human_votes` | blind A/B votes and comments from the review UI |

For analysis, DuckDB can read the SQLite file directly (`ATTACH 'bench.sqlite' (TYPE sqlite)`).

## Usage

Run from the repository root, with the virtual environment of the backend (`bench/__init__.py` makes the
app modules of `backend/` importable):

```bash
pip install -r backend/requirements.txt -r bench/requirements.txt          # app + bench-only dependencies
python -m bench.run bench/configs/campaign-2026-11_models.yaml --check     # validate config + dataset
python -m bench.run bench/configs/campaign-2026-11_models.yaml --dry-run   # number of calls + estimated cost
python -m bench.run bench/configs/campaign-2026-11_models.yaml --limit 1   # quick test on 1 lesson
python -m bench.run bench/configs/campaign-2026-11_models.yaml             # generation + scoring
python -m bench.run bench/configs/... --only score                         # re-compute metrics only
python -m bench.run bench/configs/... --steps edition --models gpt-5.4     # subset
python -m bench.review_app                                                 # browse the results
```

A launch runs **generate → score**; the results are browsed with the [review app](#review-app). Scoring computes the metrics of each step on the
successful generations of the campaign (cached ones included) and stores them in `scores`;
deterministic metrics are always re-computed (cheap), judge metrics only when not cached (see
[LLM-based metrics](#llm-based-metrics)), metrics not implemented yet are skipped.
`--only generate|score` runs a single phase.

Other options: `--workers N` (parallel calls, default `defaults.workers` or 1), `--yes` (no
confirmation), `--flex` (OpenRouter flex tier, see [Budget](#budget)), `--verbose` (show the logs of the app code). Each call is retried
`defaults.max_retries` times within a run (except non-retryable errors such as a truncated output),
then recorded as failed and retried at the next launch.

API keys are read from `backend/.env` (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`...).
Set `LITELLM_LOCAL_MODEL_COST_MAP=True` to prevent LiteLLM from downloading its price table.

## Budget

Prices are read from `configs/pricing.yaml`, the single price list of all campaigns, in USD per
million input / output tokens:

```yaml
- id: openai/gpt-5.4          # model id, as in the campaigns
  price: [2.5, 15]            # or { input_per_mtok: 2.5, output_per_mtok: 15 }
  flex: 0.5                   # optional: flex price = standard price x 0.5
- id: openai/gpt-5.4
  provider: openai            # optional: price for this provider only
  price: [2.5, 15]
```

**Flex tier** (`--flex`, in `bench.run` and `bench.gold`): the models called through OpenRouter
that have a `flex` ratio are called with `service_tier: flex` (app parameter `use_flex`), and their
estimated and actual costs use the flex price. The other models keep the standard tier (the plan
lists them). Flex calls are cheaper but can be slower or refused when capacity is short (then
retried like any error): raise `timeout_s` if needed. Flex does not change the cache key, so cached
generations are reused; the generations record `use_flex: true` in their params.

Audio input (transcription step) is priced separately: optional `audio_price` (USD per million
audio input tokens, defaults to the input price; multiplied by the `flex` ratio with `--flex`)
and `audio_tokens_per_second` (used for the estimate, default 32), e.g.

```yaml
- id: google/gemini-3.8-flash
  price: [0.75, 3.75]
  audio_price: 1.0
  audio_tokens_per_second: 32
```

The estimate counts `audio_end` seconds × `audio_tokens_per_second` audio tokens per call (the
plan prints them, included in "tokens in"). The actual cost comes from the provider when it
reports it (OpenRouter `usage.cost`), else from the audio / text token counts of the response.

A model is priced by the entry with its id and provider, else by the entry with its id and no
provider. `--check` reports an error for a model used by a step without a price, and a warning
for a `price` left in a campaign (ignored). The cost of each call is stored with the generation, so
changing a price only affects the next calls. Before running, the
estimated cost of the calls that are not cached is displayed; the run does not start if it exceeds
`budget.max_usd`, and asks for confirmation if `budget.dry_run_estimate` is true. During the run, no
new call is started once the actual cost of the run + the estimate of the running calls and of the
next call would exceed `budget.max_usd` (the run is then marked `budget_exceeded`). The budget
applies per run; tokens of failed calls are counted when the adapter reports them.

Token estimates are rough (~3.5 characters per token, see `estimate_<step>` in `steps.py`) and do
not include the reasoning tokens of thinking models: compare with the actual cost of a first
`--limit 1` run. Judge calls count
too: for edition and summary they cost about as much as the generation itself (the judge reads the
whole input for faithfulness).

## Faithfulness of a synthesis

A multi-document synthesis (Synthesis tab of a booklet) is not a step of the campaigns: there is no
gold for it. `bench/synthesis.py` checks the text of one synthesis, section by section, because a
valid reference does not prove that the claim is supported:

1. in the app, **Export the synthesis** in Markdown with **Add the text of the cited paragraphs**
   (this file is private data, like `data/`: keep it out of git);
2. from the repository root: `python -m bench.synthesis <export.md> --config bench/configs/<campaign>.yaml`
   (only the `judge` section of the campaign is used; `--limit 3` for a quick test, `--no-sefaria`
   to skip the reference checks). The estimated cost is shown before the calls.

The source of a section is the set of paragraphs it cites, so a claim that comes from a paragraph
that is not cited is counted as not supported. The value is the one of `faithfulness` with its
default policy. Two more findings are computed without any call and do not change the value:
`misplaced` (the evidence is in another paragraph than the one cited after the claim) and `uncited`
(no citation after the claim in its paragraph).

The results are browsed in the [review app](#review-app) (`Synthesis faithfulness`), which reads
`results/synthesis/views/<name>.json`; a summary is written in `reports/<name>_faithfulness.md`. Both
are those of the last command on this export. The judgments are stored in
`results/synthesis/<name>.json`: after a failure, or when some sections change, only the missing
ones are judged again. Running the same command again without change makes no call: it only
rewrites the report and the file of the review app.

## Review app

The results are browsed with a local app (there is no HTML report):
`python -m bench.review_app` (from the repository root, options `--port 8765`, `--no-browser`, `--reload`)
starts a FastAPI server and opens a Vue.js page:

- **campaigns**: the campaign files of `configs/` (selector in the header), last run and cost;
- **synthesis faithfulness** (below the campaigns, and in the selector): one card per synthesis
  checked with [`bench.synthesis`](#faithfulness-of-a-synthesis); its sections in a table (click a
  column for the worst first), then per section the text with the findings highlighted and the
  citations, the cited paragraphs next to it, and the list of findings: claims not supported,
  misplaced citations, uncited claims;
- **dashboard** of a campaign: lessons, models, generation and judge cost, runs, and per step a
  scatter chart (one point per model × prompt, both axes selectable among the metric columns,
  their details and the costs: USD / call with or without the judge, total, judge, s / call;
  default: the [global score](#global-score), else the first metric, vs USD / call; the choice is
  remembered per step; dashed line: the best trade-offs, candidates failing a gate left out) and
  a
  table with one row per model × prompt: for each metric (and metric detail) the mean over lessons
  of the mean over repeats ± the spread between repeats, the best value per column in green, calls
  OK / planned, cost and latency per call, the calls without output, and a grey row scoring a
  non-model text: "input, unchanged" for correction (the raw transcript, i.e. the level to beat),
  "ASR (initial.md)" for transcription (the other way of transcribing, before its correction),
  "reference (edited.md / summary.md)" for edition and summary (the level of the hand-made
  reference; judge metrics are not computed on it);
- **step**: the same table with the models to compare ticked, and a lesson × model matrix for a
  chosen metric (or metric detail);
- **lesson** (click a lesson): gold vs the outputs of the selected models (chips), previous / next
  lesson, repeat selector. Correction: the segments where the initial transcript or a model
  differs from `corrected.md`, with counts per model. When the step has the Hebrew-script metrics
  (hebrew_identification, wer_french...), the differences are the categories of
  `metrics/hebrew.compare_unit`, the function of the metrics, run with their options: the counters
  equal the details of hebrew_identification / wer_french. Severity: red (semantic error:
  `wrong_word`, `latin_uncorrected`, `missing`, `french_error`; solid underline), purple (content
  drift: insertion / replacement of more than 3 words; wavy underline), orange (instruction or
  word form not respected: `latin_correct`, `form_variant`, `unvocalized`; dashed), yellow
  (harmless: `spelling_variant`, `prefix_variant`, `french_variant`; dotted), gray (cosmetic: `minor` such as 2 /
  deux, `exact_niqqud`); ‸ = missing words. Hovering a word shows its category, the gold form and
  the rendering of both forms through the glossary. The initial column only grays the words
  changed by the gold; doubt tags of the gold are outlined (counted as questionable gold
  entries). Hebrew passages are isolated (`<bdi dir="rtl">`, punctuation outside) so punctuation
  stays on the French side. When the step has `correction_judge`, a toggle **before / after
  judge** (after by default once judged) recolors by impact: each red / purple difference takes
  the level of its verdict, critical (red, severity 3), significant (orange, 2), minor (yellow, 1),
  none (gray: severity 0, or the output is right / both acceptable); orange differences become
  yellow and harmless variants gray (never judged). The tooltip adds the verdict (severity,
  recoverable, who is right, explanation); gold suspects are outlined in blue; a red / purple
  difference without verdict (not judged yet, or the gold changed since: verdicts are matched on
  the segment and the texts of the discrepancy) keeps its color with a "?". The counters after
  the judge (critical, significant, gold suspects...) equal the correction_judge details.
  Transcription: the same view by audio chunk, with an audio player (see
  [Transcription](#transcription-multimodal)). Lessons with an audio file also get the player
  and ▶ buttons in the Hebrew-script correction view.
  Otherwise (transliterated Hebrew): red = still counted by wer_fold,
  orange = transliteration variant counted by wer_norm only, yellow = case, accents, apostrophes or
  hyphens; punctuation and spacing are
  ignored, case counts unless `report.correction_errors.case_sensitive: false`; edition / summary: gold and outputs side by side (rendered or raw
  markdown, optionally the input), the judge verdicts per idea (`Ideas`, quotes on hover), the
  claims not supported (`Claims`: category, severity, explanation, output and source quotes with
  their timestamps, Sefaria link and check of the reference; click a claim to show its passage in
  the output, highlighted by category); ideas: the same idea views, and `Support`, each extracted idea
  with its verdict, its type and its paragraphs (click it to read them); every step: all scores and their details (`Scores`).

The app reads `results/bench.sqlite` read-only and plans the jobs like `bench.run` (same cache
keys), so it shows what the campaign would use; it reloads a campaign when its file or the
database changes. Vue and marked are served from `frontend/node_modules` when installed, else
from a CDN. JSON API: `/api/syntheses`, `/api/syntheses/<name>`, `/api/campaigns`, `/api/campaigns/<campaign file>`,
`.../steps/<step>`, `.../steps/<step>/lessons/<lesson>?candidates=<model>|<prompt>,...&repeat=0`
`.../lessons/<lesson>/audio` (audio of the lesson as the step uses it, HTTP Range), `PUT
.../lessons/<lesson>/gold-segment` (edit one segment of corrected.md) (docs at `/api/docs`).

Planned:
- matrix model × step: mean score with confidence interval (bootstrap), cost per lesson, latency;
- coverage vs faithfulness chart for edition and summary;
- per-lesson details and the lessons where a candidate is worse than the baseline;
- judge calibration (agreement with the human labels).

The local review UI (FastAPI + Vue.js) is used to investigate the details:
- **dashboard** of runs and scores;
- **lesson explorer**: input, gold and outputs side by side, diff view for correction, missed ideas
  and unsupported claims highlighted;
- **blind review**: two anonymized outputs in random order, A / B / tie (keyboard shortcuts);
- **judge calibration**: human votes vs judge verdicts, with the disagreements to review.
