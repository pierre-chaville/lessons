"""Adapters between the bench and the app code.

Every adapter follows the same contract:

    def <step>(text: str, *, item, provider: str, model: str, prompt: str, params: dict,
               timeout: float) -> dict
        returns {"output": str | dict, "tokens_in": int, "tokens_out": int,
                 "cost_usd": float | None, "meta": dict, "audio_tokens_in": int (optional)}

- `text`: input of the step (content of initial.md / corrected.md / previous output); empty for
  the audio steps (dataset.AUDIO_TASKS), whose input is the audio file of `item`
- `item`: the LessonItem being processed
- `provider`: `openai`, `anthropic` or `openrouter` (case-insensitive)
- `model`: model id as the provider expects it (`gpt-5.4` for openai, `openai/gpt-5.4` for openrouter)
- `prompt`: content of the prompt file
- `params`: model params of the campaign + step-specific params
- `timeout`: timeout of each LLM call, in seconds

`cost_usd` is None when the provider does not report it; the runner computes it from the
model price (`audio_tokens_in`, the audio part of `tokens_in`, at the audio price). `meta` holds
step-specific diagnostics stored with the generation.
An adapter raises StepError when the generation must be recorded as failed.

For the cost estimate before a run, `estimate_<function>(text, prompt, params)` returns the
expected (tokens_in, tokens_out) of one call; `estimate_tokens` is used when it is not defined.
Audio steps get `item=` as well; their audio tokens are estimated by the runner (duration x
`audio_tokens_per_second` of configs/pricing.yaml), not by the estimator.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import math
from typing import Any, Optional

from bench.dataset import Segment, format_transcript, parse_transcript

# Bump when the code of an adapter (or of the app function it calls) changes. See README "Cache".
VERSIONS = {
    "transcription": 1,
    "correction": 2,  # 2: glossary applied by default
    "edition": 2,
    "summary": 2,
    "ideas": 1,
}

PROVIDERS = {"openai": "OpenAI", "anthropic": "Anthropic", "openrouter": "OpenRouter"}
_LLM_PARAMS = {"temperature", "max_tokens", "thinking_mode", "use_flex"}
# Step params that do not change the output (side effects only): left out of the cache key.
CACHE_NEUTRAL_PARAMS = {"extract_glossary"}


class StepError(RuntimeError):
    """The generation failed and must be recorded as such (and retried at the next launch).

    `retryable=False` when retrying in the same run cannot help (invalid params, truncation).
    `tokens_in` / `tokens_out` are the tokens already consumed, counted in the cost;
    `audio_tokens_in` is the audio part of `tokens_in` (priced at the audio price).
    """

    def __init__(self, message: str, *, retryable: bool = True, tokens_in: int = 0, tokens_out: int = 0,
                 audio_tokens_in: int = 0):
        super().__init__(message)
        self.retryable = retryable
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.audio_tokens_in = audio_tokens_in


def provider_name(provider: str) -> str:
    """`openrouter` -> "OpenRouter" (the name expected by the app's `get_llm_model`)."""
    name = PROVIDERS.get(str(provider).lower())
    if name is None:
        raise StepError(
            f"unsupported provider {provider!r}: the app supports {', '.join(PROVIDERS)}", retryable=False
        )
    return name


def _check_params(params: dict, step_params: set[str]) -> None:
    unknown = set(params) - _LLM_PARAMS - step_params
    if unknown:
        raise StepError(
            f"unknown params {sorted(unknown)} (allowed: {sorted(_LLM_PARAMS | step_params)})", retryable=False
        )


def _parse_input_transcript(text: str) -> list[Segment]:
    segments, problems = parse_transcript(text)
    if problems or not segments:
        raise StepError(
            f"input is not a valid transcript ({len(problems)} invalid lines, {len(segments)} segments)",
            retryable=False,
        )
    return segments


def approx_tokens(text: str) -> int:
    """Rough token count for cost estimates (~3.5 characters per token for French)."""
    return math.ceil(len(text) / 3.5)


def estimate_tokens(text: str, prompt: str, params: dict) -> tuple[int, int]:
    """Default estimate: one call reading prompt + input and writing about as much as the input."""
    tokens_in = approx_tokens(prompt) + approx_tokens(text)
    return tokens_in, min(approx_tokens(text), int(params.get("max_tokens") or 10**9))


async def _close_async_clients(llm) -> None:
    """Close the async HTTP client of a LangChain chat model (ChatOpenAI: root_async_client,
    ChatAnthropic: _async_client once created)."""
    llm = getattr(llm, "_llm", llm)  # RecordingLLM
    clients = [getattr(llm, "root_async_client", None), vars(llm).get("_async_client")]
    for client in clients:
        if client is not None and hasattr(client, "close"):
            try:
                await client.close()
            except Exception:
                pass


def run_async(coro, llm):
    """asyncio.run(coro), closing the model's HTTP connections before the event loop closes: otherwise
    httpx closes them when the client is garbage collected, on a closed loop ("Event loop is closed")."""
    async def main():
        try:
            return await coro
        finally:
            await _close_async_clients(llm)

    return asyncio.run(main())


def structured_call(schema, full_prompt: str, *, provider: str, model: str, params: dict,
                    timeout: float) -> tuple[Any, dict]:
    """One LLM call with a structured output (LangChain `with_structured_output`, pydantic `schema`).
    Returns (parsed object, {"tokens_in", "tokens_out"}); raises StepError on failure.
    Param `structured_output_method`: method of with_structured_output (default: the provider
    default, i.e. a forced function call; when the model refuses forced tool calls, e.g. Claude
    with thinking or OpenAI reasoning models, the call is redone with `json_schema`)."""
    method = params.get("structured_output_method")

    def invoke(method: Optional[str]):
        # run_async closes the model's HTTP client: each call needs its own model
        llm = _build_llm(provider, model, params, default_max_tokens=16000)
        structured = llm.with_structured_output(schema, include_raw=True, **({"method": method} if method else {}))

        async def call():
            return await asyncio.wait_for(structured.ainvoke(full_prompt), timeout)

        return run_async(call(), llm)

    try:
        try:
            response = invoke(method)
        except Exception as error:
            if method or not _refuses_forced_tools(error):
                raise
            response = invoke("json_schema")
    except asyncio.TimeoutError:
        raise StepError(f"timeout after {timeout}s")
    raw = response.get("raw")
    usage = getattr(raw, "usage_metadata", None) or {}
    tokens = {"tokens_in": int(usage.get("input_tokens") or 0), "tokens_out": int(usage.get("output_tokens") or 0)}
    metadata = getattr(raw, "response_metadata", None) or {}
    if metadata.get("finish_reason") == "length" or metadata.get("stop_reason") == "max_tokens":
        raise StepError("output truncated (max_tokens reached)", retryable=False, **tokens)
    parsed = response.get("parsed")
    if parsed is None:
        raise StepError(f"invalid structured output: {response.get('parsing_error')}", **tokens)
    return parsed, tokens


_FORCED_TOOL_ERRORS = ("tool_choice", "function tools with reasoning_effort")


def _refuses_forced_tools(error: Exception) -> bool:
    """400 of a model that cannot be forced to call the structured-output tool."""
    text = str(error).lower()
    return "400" in text and any(marker in text for marker in _FORCED_TOOL_ERRORS)


def _build_llm(provider: str, model: str, params: dict, default_max_tokens: int):
    from app.services.shared.llm_utils import get_llm_model

    return get_llm_model(
        provider=provider_name(provider),
        model=model,
        temperature=params.get("temperature", 0.0),
        max_tokens=params.get("max_tokens", default_max_tokens),
        thinking_mode=params.get("thinking_mode"),
        use_flex=bool(params.get("use_flex", False)),
    )


class RecordingLLM:
    """Wraps a LangChain chat model to record usage, raw outputs and errors.

    App functions often catch LLM errors and fall back to their input; the bench must
    not score such a fallback as a real generation, so errors are recorded here.
    """

    def __init__(self, llm, timeout: Optional[float]):
        self._llm = llm
        self._timeout = timeout
        self.tokens_in = 0
        self.tokens_out = 0
        self.audio_tokens_in = 0  # part of tokens_in (usage_metadata.input_token_details.audio)
        self.calls = 0
        self.outputs: list[str] = []
        self.errors: list[str] = []
        self.truncated = 0
        self._reported_costs: list[float] = []  # cost reported by the provider (OpenRouter usage.cost)

    @property
    def reported_cost(self) -> Optional[float]:
        """Sum of the costs reported by the provider, None unless every answered call reported one."""
        if not self.outputs or len(self._reported_costs) != len(self.outputs):
            return None
        return sum(self._reported_costs)

    def usage(self) -> dict:
        """Tokens consumed, in the StepError / adapter result format."""
        return {"tokens_in": self.tokens_in, "tokens_out": self.tokens_out, "audio_tokens_in": self.audio_tokens_in}

    async def ainvoke(self, prompt, **kwargs):
        self.calls += 1
        try:
            response = await asyncio.wait_for(self._llm.ainvoke(prompt, **kwargs), self._timeout)
        except asyncio.TimeoutError:
            self.errors.append(f"timeout after {self._timeout}s")
            raise
        except Exception as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}")
            raise
        usage = getattr(response, "usage_metadata", None) or {}
        self.tokens_in += int(usage.get("input_tokens") or 0)
        self.tokens_out += int(usage.get("output_tokens") or 0)
        self.audio_tokens_in += int((usage.get("input_token_details") or {}).get("audio") or 0)
        metadata = getattr(response, "response_metadata", None) or {}
        if metadata.get("finish_reason") == "length" or metadata.get("stop_reason") == "max_tokens":
            self.truncated += 1
        cost = (metadata.get("token_usage") or {}).get("cost")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            self._reported_costs.append(float(cost))
        self.outputs.append(str(getattr(response, "content", response) or ""))
        return response

    def raise_if_failed(self) -> None:
        usage = self.usage()
        if self.errors:
            raise StepError(f"{len(self.errors)}/{self.calls} LLM call(s) failed; first: {self.errors[0]}", **usage)
        if self.truncated:
            raise StepError(
                f"{self.truncated}/{self.calls} LLM output(s) truncated (max_tokens reached)", retryable=False, **usage
            )


# --------------------------------------------------------------------------- #
# Transcription (multimodal LLM, audio input)
# --------------------------------------------------------------------------- #

_TRANSCRIPTION_PARAMS = {"min_chunk_s", "target_chunk_s", "max_chunk_s", "max_concurrency", "glossary",
                         "extract_glossary", "speakers"}
SPEAKERS_DEFAULT = "default"  # step param `speakers`: the lesson's speaker(s) (meta.yaml), else the app default
SPEAKERS_NONE = "none"
# Providers that accept audio input, as the app (app.services.transcription.multimodal_transcribe._resolve_model_preset).
AUDIO_PROVIDERS = {"openai", "openrouter"}
# Output estimate without gold: French speech, ~2.5 words/s, ~1.4 tokens/word.
_SPEECH_TOKENS_PER_SECOND = 3.5


def _chunk_lengths(params: dict) -> tuple[float, float, float]:
    from app.services.transcription.multimodal_transcribe import MAX_CHUNK_SECONDS, MIN_CHUNK_SECONDS, TARGET_CHUNK_SECONDS

    lengths = (float(params.get("min_chunk_s", MIN_CHUNK_SECONDS)),
               float(params.get("target_chunk_s", TARGET_CHUNK_SECONDS)),
               float(params.get("max_chunk_s", MAX_CHUNK_SECONDS)))
    if not 0 < lengths[0] <= lengths[1] <= lengths[2]:
        raise StepError(f"chunk lengths must satisfy 0 < min_chunk_s <= target_chunk_s <= max_chunk_s, "
                        f"got {lengths[0]:g} / {lengths[1]:g} / {lengths[2]:g}", retryable=False)
    return lengths


def check_speakers_param(value: Any) -> Optional[str]:
    """Problem of the step param `speakers` (`default`, `none` or a list of speaker names), else None."""
    if value in (SPEAKERS_DEFAULT, SPEAKERS_NONE):
        return None
    if isinstance(value, list) and value and all(isinstance(n, str) and n.strip() for n in value):
        return None
    return f"'speakers' must be {SPEAKERS_DEFAULT!r}, {SPEAKERS_NONE!r} or a list of speaker names, got {value!r}"


@functools.lru_cache(maxsize=1)
def _app_speakers() -> tuple:
    """(name, voice sample, format, duration in seconds) of the speakers of the app DB in display
    order (the first is the default speaker), read once per process."""
    from sqlmodel import Session, select

    from app.core.database import engine
    from app.models.speaker import Speaker

    with Session(engine) as session:
        return tuple((s.name, s.voice_sample, s.voice_sample_format, s.voice_sample_duration or 0.0)
                     for s in session.exec(select(Speaker).order_by(Speaker.sort_order, Speaker.id)).all())


def meta_speakers(item: Any) -> list[str]:
    """`speaker` of the lesson meta.yaml: one name or a list of names (dataset checks the type)."""
    value = (item.meta or {}).get("speaker")
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [n for n in value if isinstance(n, str)] if isinstance(value, list) else []


def lesson_speakers(item: Any, params: dict) -> list[str]:
    """Names of the speakers whose voice samples go with every chunk, as the app does for a lesson
    (app.services.transcription.lesson_speakers.get_lesson_speakers): step param `speakers` (a list of names, or
    `none`), else the `speaker` of the lesson meta.yaml (a name or a list of names), else the app
    default speaker (the first in display order). Given names are put in the display order of the app (the first is the main
    speaker); an unknown name is an error."""
    value = params.get("speakers", SPEAKERS_DEFAULT)
    problem = check_speakers_param(value)
    if problem:
        raise StepError(problem, retryable=False)
    if value == SPEAKERS_NONE:
        return []
    names = value if isinstance(value, list) else meta_speakers(item)
    known = [speaker[0] for speaker in _app_speakers()]
    if not names:
        return known[:1]
    unknown = [n for n in names if n.strip() not in known]
    if unknown:
        raise StepError(f"unknown speakers {unknown} (app DB speakers: {known})", retryable=False)
    wanted = {n.strip() for n in names}
    return [n for n in known if n in wanted]


def speaker_references(item: Any, params: dict) -> list:
    """The SpeakerReference of lesson_speakers that have a voice sample (as the app: a speaker
    without sample is not sent)."""
    from app.services.transcription.multimodal_transcribe import CHUNK_AUDIO_FORMAT, SpeakerReference

    names = set(lesson_speakers(item, params))
    return [SpeakerReference(name=name, data=data, format=fmt or CHUNK_AUDIO_FORMAT)
            for name, data, fmt, _ in _app_speakers() if name in names and data]


def speakers_input_key(item: Any, params: dict) -> Optional[str]:
    """Identity of the voice samples sent (added to the audio input key of the cache): a new or
    changed sample makes a new generation. None when no sample is sent (key unchanged)."""
    references = speaker_references(item, params)
    if not references:
        return None
    parts = [f"{r.name}:{r.format}:{hashlib.sha256(r.data).hexdigest()}" for r in references]
    return "speakers:" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def reference_audio_seconds(item: Any, params: dict) -> float:
    """Seconds of voice samples sent for a lesson: every sample goes with every chunk."""
    names = set(lesson_speakers(item, params))
    per_chunk = sum(duration for name, data, _, duration in _app_speakers() if name in names and data)
    _, target, _ = _chunk_lengths(params)
    return per_chunk * max(1, math.ceil(float(item.audio_end or 0) / target))


def estimate_transcription(text: str, prompt: str, params: dict, *, item: Any) -> tuple[int, int]:
    """Text part only (the runner adds the audio tokens): the prompt + output instructions are
    sent once per chunk; the model writes about as much as corrected.md."""
    from app.services.transcription.multimodal_transcribe import OUTPUT_INSTRUCTIONS

    seconds = float(item.audio_end or 0)
    _, target, _ = _chunk_lengths(params)
    chunks = max(1, math.ceil(seconds / target))
    per_chunk = approx_tokens(prompt) + approx_tokens(OUTPUT_INSTRUCTIONS) + 10
    gold = " ".join(s.text for s in item.corrected or [])
    tokens_out = approx_tokens(gold) if gold else math.ceil(seconds * _SPEECH_TOKENS_PER_SECOND)
    return chunks * per_chunk, tokens_out


def transcription(text: str, *, item: Any, provider: str, model: str, prompt: str, params: dict,
                  timeout: float) -> dict:
    """Multimodal transcription of the lesson audio, through
    `app.services.transcription.multimodal_transcribe.transcribe_audio_file` (the app code without DB nor storage).

    `text` is ignored: the input is `[0, item.audio_end]` of the audio file (bench.audio). The
    prompt gets the app's OUTPUT_INSTRUCTIONS appended, as in the app; one segment per chunk with
    speech. Unlike the app, Hebrew segments are not merged: the chunk boundaries are kept for the
    alignment with the gold.

    Step params:
    - min_chunk_s / target_chunk_s / max_chunk_s (default 20 / 60 / 80, as the app)
    - max_concurrency (default 10, as the app)
    - glossary (default True): apply the legacy glossary rules of the app DB, as the app does.
    - extract_glossary (default False): add the new Hebrew words and expressions of the output to
      the app DB glossary, as the app does with add_glossary_terms (see `_extract_glossary`).
    - speakers (default `default`): the voice samples of the app DB speakers sent with every chunk,
      as the app (see `lesson_speakers`): the lesson's speaker(s) (meta.yaml `speaker`), else the
      app default speaker; a list of names for every lesson; `none` for no sample.
    max_tokens defaults to the app's CHUNK_MAX_TOKENS (per chunk). Only `openai` and `openrouter`.

    A failed chunk call (timeout, provider error) is retried alone, as in the app (MAX_RETRIES
    attempts per chunk, its backoff); only a chunk still failing after them fails the step, which
    the runner may then retry whole. The recovered failures are reported in meta (`chunk_retries`).
    """
    import tempfile
    from pathlib import Path

    from bench.audio import AudioError, prepare_audio
    from app.services.transcription.multimodal_transcribe import (
        CHUNK_MAX_TOKENS, MAX_RETRIES, ChunkOutputTruncatedError, MultimodalTranscriptionError, transcribe_audio_file,
    )

    _check_params(params, _TRANSCRIPTION_PARAMS)
    if str(provider).lower() not in AUDIO_PROVIDERS:
        raise StepError(f"provider {provider!r} does not accept audio input (use {', '.join(sorted(AUDIO_PROVIDERS))})",
                        retryable=False)
    min_s, target_s, max_s = _chunk_lengths(params)
    try:
        audio = prepare_audio(item)
    except AudioError as exc:
        raise StepError(str(exc), retryable=False) from exc

    references = speaker_references(item, params)
    llm = RecordingLLM(_build_llm(provider, model, params, default_max_tokens=CHUNK_MAX_TOKENS), timeout)
    with tempfile.TemporaryDirectory(prefix="bench_transcription_") as work_dir:
        try:
            result = run_async(
                transcribe_audio_file(
                    audio.path, llm, prompt, work_dir=Path(work_dir), min_seconds=min_s, target_seconds=target_s,
                    max_seconds=max_s, max_concurrency=int(params.get("max_concurrency", 10)),
                    max_retries=MAX_RETRIES,  # per chunk, as the app: a failed chunk is retried alone
                    speaker_references=references,
                ),
                llm,
            )
        except ChunkOutputTruncatedError as exc:
            raise StepError(str(exc), retryable=False, **llm.usage()) from exc
        except Exception as exc:
            llm.raise_if_failed()  # an LLM call failed: retryable StepError with the tokens used
            # No LLM error: ffmpeg or the audio file, retrying cannot help.
            retryable = not isinstance(exc, MultimodalTranscriptionError)
            raise StepError(f"{type(exc).__name__}: {exc}", retryable=retryable, **llm.usage()) from exc
    # Every chunk answered: the errors recorded are chunk calls that succeeded on a retry.
    retried = list(llm.errors)
    llm.errors.clear()
    llm.raise_if_failed()  # truncation

    segments = [Segment(round(s["start"]), round(s["end"]), s["text"], index)
                for index, s in enumerate(result.segments, start=1)]
    if not segments:
        raise StepError(f"no speech transcribed ({result.chunks} chunks answered NONE)", **llm.usage())

    glossary_report: list = []
    if _use_glossary(params):
        from app.services.glossary.apply import apply_glossary_to_segments_with_report

        data = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
        data, glossary_report = apply_glossary_to_segments_with_report(data, _load_glossary_rules())
        segments = [Segment(s.start, s.end, d["text"], s.line) for s, d in zip(segments, data)]

    extraction = _extract_glossary(item, segments) if params.get("extract_glossary", False) else {}

    return {
        "output": format_transcript(segments),
        **llm.usage(),
        "cost_usd": llm.reported_cost,
        "meta": {
            "llm_calls": llm.calls,
            "chunk_retries": len(retried),
            "chunk_retry_errors": retried[:5],
            **result.report(),
            "segments": len(segments),
            "speaker_references": [r.name for r in references],
            "audio_file": item.audio_path.name,
            "audio_cut": audio.cut,
            "audio_end": audio.audio_end,
            "audio_tokens_in": llm.audio_tokens_in,
            "cost_reported_by_provider": llm.reported_cost is not None,
            "glossary_replacements": glossary_report,
            **extraction,
        },
    }


# --------------------------------------------------------------------------- #
# Correction
# --------------------------------------------------------------------------- #

_CORRECTION_PARAMS = {"segments_per_group", "max_concurrency", "glossary", "extract_glossary"}


@functools.lru_cache(maxsize=1)
def _load_glossary_rules() -> tuple:
    """Glossary of the app DB, read once per process (a run uses the same glossary for every call)."""
    from sqlmodel import Session

    from app.core.database import engine
    from app.services.glossary.apply import load_glossary_rules

    with Session(engine) as session:
        return tuple(load_glossary_rules(session))


def _extract_glossary(item: Any, segments: list[Segment]) -> dict:
    """As the app correction in native Hebrew mode: add the new Hebrew words and expressions of
    the output to the app DB glossary (`auto` entries, context = the merged segment) and enqueue
    the glossary completion task. The output itself is not merged (its segments must stay aligned
    with the gold): the merge only gives each expression its full context."""
    from sqlmodel import Session

    from app.core.database import engine
    from app.utils.hebrew_text import merge_hebrew_segments
    from app.services.editing.correction import add_new_hebrew_terms

    data = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
    with Session(engine) as session:
        created, task_id = add_new_hebrew_terms(session, merge_hebrew_segments(data),
                                                (item.meta or {}).get("lesson_id"))
        return {"new_glossary_entries": [e.hebrew for e in created], "glossary_completion_task": task_id}


def _use_glossary(params: dict) -> bool:
    """Step param `glossary` (default True: the app always applies the glossary)."""
    return bool(params.get("glossary", True))


async def _correct_segments(
    segments: list[Segment], llm, prompt: str, segments_per_group: int, max_concurrency: int
) -> list[str]:
    """Same grouping and per-group call as `app.services.editing.correction.correct_transcript_async`."""
    from app.services.editing.correction import correct_segment_group

    app_segments = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
    groups = [
        list(enumerate(app_segments[i : i + segments_per_group], start=i))
        for i in range(0, len(app_segments), segments_per_group)
    ]
    semaphore = asyncio.Semaphore(max_concurrency)

    async def run_group(group):
        async with semaphore:
            return await correct_segment_group(group, llm, prompt)

    results = await asyncio.gather(*(run_group(g) for g in groups))
    corrected = sorted((pair for group in results for pair in group), key=lambda pair: pair[0])
    return [text for _, text in corrected]


def _count_unparsed_lines(outputs: list[str], group_size: int) -> int:
    """Output lines the app parser could not use (e.g. the model ignored the `<id>|<text>` format)."""
    from app.services.editing.correction import _parse_compact_corrections

    unparsed = 0
    for output in outputs:
        lines = [
            line.strip()
            for line in output.splitlines()
            if line.strip() and not line.strip().startswith("```") and line.strip().upper() != "NONE"
        ]
        unparsed += max(0, len(lines) - len(_parse_compact_corrections(output, group_size)))
    return unparsed


def estimate_correction(text: str, prompt: str, params: dict) -> tuple[int, int]:
    """The prompt is sent once per group; the model only returns the segments it changes."""
    from app.services.editing.correction import COMPACT_CORRECTION_OUTPUT_INSTRUCTIONS

    segments, _ = parse_transcript(text)
    groups = max(1, math.ceil(len(segments) / int(params.get("segments_per_group", 10))))
    per_group = approx_tokens(prompt) + approx_tokens(COMPACT_CORRECTION_OUTPUT_INSTRUCTIONS) + 10
    segment_tokens = sum(approx_tokens(s.text) + 2 for s in segments)
    # Assume half of the text is rewritten (conservative: most segments are unchanged).
    return groups * per_group + segment_tokens, math.ceil(segment_tokens * 0.5)


def correction(text: str, *, item: Any, provider: str, model: str, prompt: str, params: dict,
               timeout: float) -> dict:
    """Transcript correction, through `app.services.editing.correction.correct_segment_group`.

    Step params:
    - segments_per_group (default 10, as the app worker)
    - max_concurrency (default 10)
    - glossary (default True): apply the glossary of the app DB after the LLM, as the app does.
      The glossary content is not part of the cache key: bump the step version when it changes.
    - extract_glossary (default False): add the new Hebrew words and expressions of the output to
      the app DB glossary, as the app does in native Hebrew mode (see `_extract_glossary`). Not
      part of the cache key; a cached generation is not extracted again.
    """
    _check_params(params, _CORRECTION_PARAMS)
    segments = _parse_input_transcript(text)

    segments_per_group = int(params.get("segments_per_group", 10))
    llm = RecordingLLM(_build_llm(provider, model, params, default_max_tokens=16000), timeout)
    corrected_texts = run_async(
        _correct_segments(
            segments,
            llm,
            prompt,
            segments_per_group=segments_per_group,
            max_concurrency=int(params.get("max_concurrency", 10)),
        ),
        llm,
    )
    llm.raise_if_failed()

    corrected = [Segment(s.start, s.end, t, s.line) for s, t in zip(segments, corrected_texts)]
    changed = sum(1 for a, b in zip(segments, corrected) if a.text != b.text)

    glossary_report: list = []
    if _use_glossary(params):
        from app.services.glossary.apply import apply_glossary_to_segments_with_report

        data = [{"start": s.start, "end": s.end, "text": s.text} for s in corrected]
        data, glossary_report = apply_glossary_to_segments_with_report(data, _load_glossary_rules())
        corrected = [Segment(s.start, s.end, d["text"], s.line) for s, d in zip(corrected, data)]

    extraction = _extract_glossary(item, corrected) if params.get("extract_glossary", False) else {}

    return {
        "output": format_transcript(corrected),
        "tokens_in": llm.tokens_in,
        "tokens_out": llm.tokens_out,
        "cost_usd": None,
        "meta": {
            "llm_calls": llm.calls,
            "segments": len(segments),
            "segments_changed_by_llm": changed,
            "unparsed_output_lines": _count_unparsed_lines(llm.outputs, segments_per_group),
            "glossary_replacements": glossary_report,
            **extraction,
        },
    }


# --------------------------------------------------------------------------- #
# Edition
# --------------------------------------------------------------------------- #

_EDITION_PARAMS = {"words_per_group", "max_concurrency", "glossary"}


def _word_groups(segments: list[Segment], words_per_group: int) -> list[list[Segment]]:
    """Same grouping as `app.services.editing.edition.edit_transcript_async`."""
    groups: list[list[Segment]] = []
    current: list[Segment] = []
    count = 0
    for segment in segments:
        words = len(segment.text.split())
        if current and count + words > words_per_group:
            groups.append(current)
            current, count = [], 0
        current.append(segment)
        count += words
    if current:
        groups.append(current)
    return groups


def estimate_edition(text: str, prompt: str, params: dict) -> tuple[int, int]:
    """One call per group (prompt + group text), writing about as much as it reads."""
    from app.services.editing.edition import PLAIN_TEXT_OUTPUT_INSTRUCTIONS

    segments, _ = parse_transcript(text)
    groups = _word_groups(segments, int(params.get("words_per_group", 1000))) or [[]]
    per_group = approx_tokens(prompt) + approx_tokens(PLAIN_TEXT_OUTPUT_INSTRUCTIONS) + 10
    segment_tokens = sum(approx_tokens(s.text) + 1 for s in segments)
    return len(groups) * per_group + segment_tokens, segment_tokens


def edition(text: str, *, item: Any, provider: str, model: str, prompt: str, params: dict,
            timeout: float) -> dict:
    """Edited version (markdown), through `app.services.editing.edition.edit_segment_group_with_retry`.

    Step params:
    - words_per_group (default 1000, as the app worker)
    - max_concurrency (default 10)
    - glossary (default True): apply the glossary of the app DB to the output, as the app does.
    The app paragraph post-processing (split of oversized paragraphs) is applied.
    """
    from app.services.editing.edition import _split_oversized_markdown_paragraphs, edit_segment_group_with_retry

    _check_params(params, _EDITION_PARAMS)
    segments = _parse_input_transcript(text)
    groups = _word_groups(segments, int(params.get("words_per_group", 1000)))
    llm = RecordingLLM(_build_llm(provider, model, params, default_max_tokens=16000), timeout)
    semaphore = asyncio.Semaphore(int(params.get("max_concurrency", 10)))

    async def run_group(group: list[Segment]) -> str:
        app_segments = [{"start": s.start, "end": s.end, "text": s.text} for s in group]
        async with semaphore:
            # The bench retries whole calls itself: no retry inside the app function.
            return await edit_segment_group_with_retry(app_segments, llm, prompt, max_retries=1)

    async def run_all() -> list[str]:
        return await asyncio.gather(*(run_group(g) for g in groups))

    parts = run_async(run_all(), llm)
    llm.raise_if_failed()

    markdown = _split_oversized_markdown_paragraphs("\n\n".join(p.strip() for p in parts if p and p.strip()))
    glossary_report: list = []
    if _use_glossary(params):
        from app.services.glossary.apply import apply_glossary_to_text_with_report

        markdown, glossary_report = apply_glossary_to_text_with_report(markdown, _load_glossary_rules())
        markdown = _split_oversized_markdown_paragraphs(markdown)
    if not markdown.strip():
        raise StepError("edited text is empty", tokens_in=llm.tokens_in, tokens_out=llm.tokens_out)

    return {
        "output": markdown,
        "tokens_in": llm.tokens_in,
        "tokens_out": llm.tokens_out,
        "cost_usd": None,
        "meta": {
            "llm_calls": llm.calls,
            "groups": len(groups),
            "paragraph_retries": llm.calls - len(groups),  # app retry when a paragraph is too long
            "segments": len(segments),
            "paragraphs": len([b for b in markdown.split("\n\n") if b.strip()]),
            "glossary_replacements": glossary_report,
        },
    }


# --------------------------------------------------------------------------- #
# Summary
# --------------------------------------------------------------------------- #

_SUMMARY_PARAMS = {"glossary"}


def _summary_input(text: str) -> tuple[str, str]:
    """(text to summarize, kind). A markdown text (edited.md, edition output) is sent as is; a
    transcript (pipeline from a correction step) without its timestamps, one segment per line."""
    segments, problems = parse_transcript(text)
    if segments and not problems:
        return "\n".join(s.text for s in segments), "transcript"
    return text.strip(), "text"


def estimate_summary(text: str, prompt: str, params: dict) -> tuple[int, int]:
    source, _ = _summary_input(text)
    tokens_in = approx_tokens(prompt) + approx_tokens(source) + 10
    return tokens_in, min(int(params.get("max_tokens") or 1200), math.ceil(approx_tokens(source) / 3))


def summary(text: str, *, item: Any, provider: str, model: str, prompt: str, params: dict,
            timeout: float) -> dict:
    """Summary (markdown), through `app.services.editing.summary.generate_summary_with_retry`.

    The app summarizes the edited transcript ("Edited Text"): the input is edited.md in gold mode,
    the edition output in pipeline mode.

    Step params:
    - glossary (default True): apply the glossary of the app DB to the input and the output, as
      the app does.
    max_tokens defaults to 1200, as the app.
    """
    from app.services.editing.summary import generate_summary_with_retry

    _check_params(params, _SUMMARY_PARAMS)
    source, kind = _summary_input(text)
    if not source:
        raise StepError("input is empty", retryable=False)

    glossary_report: list = []
    rules = None
    if _use_glossary(params):
        from app.services.glossary.apply import apply_glossary_to_text_with_report

        rules = _load_glossary_rules()
        source, glossary_report = apply_glossary_to_text_with_report(source, rules)

    llm = RecordingLLM(_build_llm(provider, model, params, default_max_tokens=1200), timeout)
    try:
        # The bench retries whole calls itself: no retry inside the app function.
        output = run_async(
            generate_summary_with_retry(source, llm, prompt, input_label="Edited Text", max_retries=1), llm
        )
    except Exception:
        llm.raise_if_failed()
        raise
    llm.raise_if_failed()

    output = str(output or "").strip()
    if rules is not None:
        output, output_report = apply_glossary_to_text_with_report(output, rules)
        glossary_report += output_report
    if not output:
        raise StepError("summary is empty", tokens_in=llm.tokens_in, tokens_out=llm.tokens_out)

    return {
        "output": output,
        "tokens_in": llm.tokens_in,
        "tokens_out": llm.tokens_out,
        "cost_usd": None,
        "meta": {
            "llm_calls": llm.calls,
            "input_kind": kind,
            "glossary_replacements": glossary_report,
        },
    }


# --------------------------------------------------------------------------- #
# Ideas
# --------------------------------------------------------------------------- #

_IDEAS_PARAMS = {"idea_types", "structured_output_method"}
_IDEAS_OUTPUT_TOKENS = 5000  # estimate: about 15 ideas, more tokens when the Hebrew is vocalized


def _idea_types(params: dict) -> list[dict]:
    from bench.ideas import load_idea_types

    try:
        return load_idea_types(params)
    except ValueError as error:
        raise StepError(str(error), retryable=False) from error


def ideas_input_key(text: str, params: dict) -> str:
    """Identity of the input for the cache: the text and the content of the idea types file."""
    types = json.dumps(_idea_types(params), sort_keys=True, ensure_ascii=False)
    return "|".join(hashlib.sha256(value.encode("utf-8")).hexdigest() for value in (text, types))


def estimate_ideas(text: str, prompt: str, params: dict) -> tuple[int, int]:
    from bench.ideas import lesson_paragraphs
    from app.services.lesson_ideas import build_extraction_prompt

    full_prompt = build_extraction_prompt(prompt, _idea_types(params), lesson_paragraphs(text))
    return approx_tokens(full_prompt), min(int(params.get("max_tokens") or 10**9), _IDEAS_OUTPUT_TOKENS)


def ideas(text: str, *, item: Any, provider: str, model: str, prompt: str, params: dict, timeout: float) -> dict:
    """Ideas of a lesson, with the prompt builder, the output schema and the checks of the app
    (`services.lesson_ideas`): the output holds the ideas the app would save (see bench/ideas.py).

    The input is the edited text: edited.md in gold mode, the edition output in pipeline mode.

    Step params:
    - idea_types (required): file with the list of the types given to the model.
    max_tokens defaults to 16000, as the app.
    """
    from bench.ideas import lesson_paragraphs, render_output
    from app.schemas.lesson_idea import LessonExtraction
    from app.services.lesson_ideas import IdeaExtractionError, build_extraction_prompt, validate_ideas

    _check_params(params, _IDEAS_PARAMS)
    idea_types = _idea_types(params)
    paragraphs = lesson_paragraphs(text)
    if all(paragraph["is_heading"] for paragraph in paragraphs):
        raise StepError("input has no paragraph", retryable=False)
    extraction, tokens = structured_call(
        LessonExtraction, build_extraction_prompt(prompt, idea_types, paragraphs),
        provider=provider, model=model, params=params, timeout=timeout,
    )
    try:
        parts, valid_ideas, report = validate_ideas(extraction, paragraphs, idea_types)
    except IdeaExtractionError as error:  # the app saves nothing either
        raise StepError(str(error), **tokens) from error
    return {
        "output": render_output(extraction.question_centrale, extraction.fil_conducteur, parts, valid_ideas,
                                idea_types, report),
        **tokens,
        "cost_usd": None,
        "meta": {"ideas": len(valid_ideas), "parts": len(parts), "paragraphs": len(paragraphs), "validation": report},
    }
