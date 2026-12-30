"""Lesson transcription with a multimodal LLM (alternative to Deepgram ASR).

A multimodal model cannot reliably transcribe 1h30 of audio in one call, so:

1. ffmpeg's ``silencedetect`` finds the silences of the lesson audio.
2. The audio is cut on silences into chunks of MIN..MAX seconds (targeting
   TARGET seconds), so no word is split between two chunks. A hard cut is
   only made when a window has no silence at all.
3. Each chunk is sent to the LLM (configured model preset + prompt) with a
   bounded concurrency. The model only returns the text of the chunk.
4. Each chunk becomes one transcript segment, timed by its cut points.
5. Like the ASR flow, the legacy glossary rules are applied and the result is
   saved as the raw transcript and as the corrected transcript version (in
   the configured Hebrew mode). When ``add_glossary_terms`` is set, Hebrew
   words/expressions missing from the glossary are added to it (as at the
   end of a native-Hebrew correction).

Settings come from ``transcribe.multimodal`` in the configuration.
"""

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import HumanMessage
from sqlmodel import Session

from app.config import load_config, select_transcribe_prompt
from app.utils.hashid import encode_id
from app.utils.hebrew_text import merge_hebrew_segments
from app.models import Lesson, ModelPreset
from app.models.versioning import ContentType, VersionSource
from app.schemas import TranscriptMetadata
from app.schemas.common import HebrewMode, parse_hebrew_mode
from app.services.editing.correction import add_new_hebrew_terms
from app.services.glossary.apply import apply_glossary_to_segments_with_report, load_glossary_rules
from app.services.shared.llm_utils import get_llm_model
from app.services.transcription.lesson_speakers import get_lesson_speakers
from app.services.shared.versioning import update_content
from app.core.storage import download_audio_bytes, get_audio_object_key, s3_enabled

logger = logging.getLogger(__name__)

# Chunking (seconds)
MIN_CHUNK_SECONDS = 20.0
TARGET_CHUNK_SECONDS = 60.0
MAX_CHUNK_SECONDS = 80.0
# Silence detection: level below which audio counts as silence, minimal length.
SILENCE_NOISE_DB = -30
SILENCE_MIN_SECONDS = 0.3
# Among silences near the target length, prefer longer (safer) ones: each
# second of silence (capped) is worth this many seconds of distance to target.
SILENCE_LENGTH_BONUS = 4.0
SILENCE_LENGTH_BONUS_CAP_SECONDS = 1.5

# Chunk audio sent to the model: mono 64 kbit/s MP3.
CHUNK_AUDIO_FORMAT = "mp3"
CHUNK_AUDIO_ARGS = ["-vn", "-map", "0:a:0", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "64k"]

DEFAULT_MAX_CONCURRENCY = 10
# Provider error details kept in logs and task errors.
MAX_ERROR_DETAIL_CHARS = 500
# Output budget per chunk: ~1 min of speech is a few hundred tokens; the rest
# leaves room for reasoning tokens when the preset enables thinking.
CHUNK_MAX_TOKENS = 8000

MAX_RETRIES = 5
# Content-moderation refusals of the main model before a chunk goes to the
# fallback model preset (a refusal sometimes passes on a retry).
MODERATION_REFUSALS_BEFORE_FALLBACK = 2
# Markers of a content-moderation refusal in a provider error (Alibaba/Qwen:
# data_inspection_failed; OpenAI/Azure: content_filter / content_policy).
CONTENT_REFUSAL_MARKERS = (
    "data_inspection_failed",
    "content_filter",
    "content_policy",
    "inappropriate content",
)
INITIAL_RETRY_DELAY = 1.0
MAX_RETRY_DELAY = 60.0

# Used when the prompt of the preferences is empty.
DEFAULT_PROMPT = """Un rav francophone donne un cours de Torah en français et cite des mots, des expressions et des passages en hébreu.

Transcris fidèlement cet extrait dans les langues parlées.
Ecris les mots et citations en hébreu avec l'alphabet hébraïque.

#### RÈGLES D'ÉCRITURE DE L'HÉBREU

Écris tout mot ou expression prononcé en hébreu ou en araméen en écriture hébraïque,
entièrement vocalisée (nikoud), y compris les préfixes.

1. Orthographe vocalisée standard (ktiv haser) : n'ajoute pas les vav et yod que l'écriture
   non vocalisée (ktiv male) insère pour aider la lecture. Garde ceux qui appartiennent à
   l'orthographe vocalisée standard du mot.

   * Correct : מִצְוֹת, שֻׁלְחָן, לִלְמֹד   | Incorrect : מִצְווֹת, שׁוּלְחָן, לִילְמוֹד

   * Le vav reste : תּוֹרָה, שָׁבוּעוֹת, גָּלוּת, יוֹם, אֱמוּנָה
2. Citations de versets et noms bibliques : reproduis l'orthographe du texte massorétique
   (sans te'amim), par exemple חָרוּת עַל הַלֻּחֹת, יְהוֹשֻׁעַ.
3. Araméen : vocalisation traditionnelle des éditions du Talmud.
4. Signes : dagesh selon les règles de grammaire, mappik dans le הּ final prononcé,
   point distinguant שׁ et שׂ. Pas de te'amim ni de meteg. Abréviations avec ׳ et ״ (רַשִׁ״י).
5. Vocalise 100 % des mots hébreux, uniformément."""
# Always appended to the prompt: the output is stored as is.
OUTPUT_INSTRUCTIONS = (
    "Ne traduis pas et ne résume pas. Renvoie uniquement la transcription, sans "
    "commentaire. Si l'extrait ne contient aucune parole, renvoie exactement NONE."
)
NO_SPEECH_MARKER = "NONE"

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


class MultimodalTranscriptionError(Exception):
    """Configuration or processing error of a multimodal transcription."""


class ChunkOutputTruncatedError(MultimodalTranscriptionError):
    """The model stopped at max_tokens: retrying would give the same result."""


@dataclass(frozen=True)
class SpeakerReference:
    """A voice sample sent with every chunk so the model can recognise a speaker."""

    name: str
    data: bytes
    format: str = CHUNK_AUDIO_FORMAT


@dataclass(frozen=True)
class AudioChunk:
    index: int
    start: float
    end: float
    path: Path | None = None

    @property
    def duration(self) -> float:
        return self.end - self.start


# ── ffmpeg ────────────────────────────────────────────────────────────────────


def ffmpeg_executable() -> str:
    """ffmpeg binary: $FFMPEG_BINARY, then PATH, then the imageio-ffmpeg wheel if installed."""
    configured = os.environ.get("FFMPEG_BINARY", "").strip()
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # optional dependency, bundles a static ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise MultimodalTranscriptionError(
            "ffmpeg is required for multimodal transcription: install it, set "
            "FFMPEG_BINARY, or install the imageio-ffmpeg package"
        ) from exc


def _run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    command = [ffmpeg_executable(), "-hide_banner", "-nostdin", *args]
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        tail = "\n".join(result.stderr.strip().splitlines()[-5:])
        raise MultimodalTranscriptionError(f"ffmpeg failed ({result.returncode}): {tail}")
    return result


def parse_silencedetect_output(stderr: str) -> tuple[float, list[tuple[float, float]]]:
    """Parse ffmpeg stderr: (input duration, [(silence_start, silence_end), ...])."""
    duration_match = _DURATION_RE.search(stderr)
    if not duration_match:
        raise MultimodalTranscriptionError("Could not read the audio duration from ffmpeg")
    hours, minutes, seconds = duration_match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    silences: list[tuple[float, float]] = []
    pending_start: float | None = None
    for line in stderr.splitlines():
        start_match = _SILENCE_START_RE.search(line)
        if start_match:
            pending_start = max(0.0, float(start_match.group(1)))
            continue
        end_match = _SILENCE_END_RE.search(line)
        if end_match and pending_start is not None:
            silences.append((pending_start, min(duration, float(end_match.group(1)))))
            pending_start = None
    if pending_start is not None:  # silence running until the end of the file
        silences.append((pending_start, duration))
    return duration, silences


def analyze_audio(path: Path) -> tuple[float, list[tuple[float, float]]]:
    """Return the audio duration and its silences, with one ffmpeg pass."""
    result = _run_ffmpeg(
        [
            "-nostats",
            "-i",
            str(path),
            "-af",
            f"silencedetect=noise={SILENCE_NOISE_DB}dB:d={SILENCE_MIN_SECONDS}",
            "-f",
            "null",
            "-",
        ]
    )
    return parse_silencedetect_output(result.stderr)


def plan_chunks(
    duration: float,
    silences: list[tuple[float, float]],
    min_seconds: float = MIN_CHUNK_SECONDS,
    target_seconds: float = TARGET_CHUNK_SECONDS,
    max_seconds: float = MAX_CHUNK_SECONDS,
) -> tuple[list[tuple[float, float]], int]:
    """Cut [0, duration] into chunks on silences.

    Each cut is the middle of a silence such that the chunk lasts between
    ``min_seconds`` and ``max_seconds`` and the remainder is not shorter than
    ``min_seconds``; among those, the cut closest to ``target_seconds`` wins,
    with a bonus for longer silences. Without any silence in the window, the
    chunk is cut at ``target_seconds`` (a "hard cut", which may split a word).

    Returns (chunks as (start, end), number of hard cuts).
    """
    if duration <= 0:
        return [], 0
    candidates = sorted(((s + e) / 2, e - s) for s, e in silences if e > s)
    chunks: list[tuple[float, float]] = []
    hard_cuts = 0
    start = 0.0
    while duration - start > max_seconds:
        low = start + min_seconds
        high = min(start + max_seconds, duration - min_seconds)
        target = start + target_seconds
        best: tuple[float, float] | None = None
        best_score = float("inf")
        for cut, length in candidates:
            if cut < low:
                continue
            if cut > high:
                break
            bonus = SILENCE_LENGTH_BONUS * min(length, SILENCE_LENGTH_BONUS_CAP_SECONDS)
            score = abs(cut - target) - bonus
            if score < best_score:
                best, best_score = (cut, length), score
        if best is None:
            cut = target
            hard_cuts += 1
        else:
            cut = best[0]
        chunks.append((round(start, 3), round(cut, 3)))
        start = cut
    if duration - start > 0.05 or not chunks:
        chunks.append((round(start, 3), round(duration, 3)))
    else:  # negligible tail: extend the last chunk to the end
        last_start, _ = chunks.pop()
        chunks.append((last_start, round(duration, 3)))
    return chunks, hard_cuts


def split_audio(source: Path, plan: list[tuple[float, float]], out_dir: Path) -> list[AudioChunk]:
    """Encode the chunks of ``plan`` into ``out_dir`` with one ffmpeg pass."""
    if not plan:
        return []
    pattern = out_dir / f"chunk_%04d.{CHUNK_AUDIO_FORMAT}"
    args = ["-loglevel", "error", "-i", str(source), *CHUNK_AUDIO_ARGS]
    if len(plan) > 1:
        cut_times = ",".join(f"{end:.3f}" for _, end in plan[:-1])
        args += ["-f", "segment", "-segment_times", cut_times, "-reset_timestamps", "1"]
    else:
        args += ["-f", "segment", "-segment_time", "999999"]
    args.append(str(pattern))
    _run_ffmpeg(args)

    files = sorted(out_dir.glob(f"chunk_*.{CHUNK_AUDIO_FORMAT}"))
    if len(files) < len(plan):
        raise MultimodalTranscriptionError(
            f"ffmpeg produced {len(files)} audio chunks instead of {len(plan)}"
        )
    # A trailing extra file can only be a few milliseconds of audio: ignored.
    return [
        AudioChunk(index=index, start=start, end=end, path=files[index])
        for index, (start, end) in enumerate(plan)
    ]


# ── LLM calls ─────────────────────────────────────────────────────────────────


def _format_clock(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    return f"{total // 60:02d}:{total % 60:02d}"


def _is_rate_limit(error: Exception) -> bool:
    message = str(error).lower()
    return any(
        marker in message
        for marker in ("rate limit", "rate_limit", "429", "too many requests", "quota")
    )


def describe_llm_error(error: Exception) -> str:
    """The error message, plus the upstream provider's own message when available.

    OpenRouter answers "Provider returned error" and puts the provider name and
    its raw response in ``error.metadata``, which the OpenAI SDK exposes as
    ``exc.body`` but leaves out of ``str(exc)``.
    """
    message = str(error)
    body = getattr(error, "body", None)
    metadata = body.get("metadata") if isinstance(body, dict) else None
    if not isinstance(metadata, dict):
        return message
    details = []
    if metadata.get("provider_name"):
        details.append(f"provider={metadata['provider_name']}")
    raw = metadata.get("raw")
    if raw:
        raw_text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        details.append(f"raw={' '.join(raw_text.split())[:MAX_ERROR_DETAIL_CHARS]}")
    return f"{message} ({', '.join(details)})" if details else message


def is_content_refusal(error: Exception) -> bool:
    """True when the provider refused the input through content moderation."""
    text = describe_llm_error(error).lower()
    return any(marker in text for marker in CONTENT_REFUSAL_MARKERS)


def _finish_reason(response: Any) -> str | None:
    metadata = getattr(response, "response_metadata", None) or {}
    reason = metadata.get("finish_reason") or metadata.get("stop_reason")
    return str(reason).lower() if reason else None


def clean_chunk_text(output: str) -> str:
    """Single-line transcript text of a chunk ('' when the model heard no speech)."""
    text = " ".join(str(output or "").split())
    if text.strip("`").strip().upper().rstrip(".") == NO_SPEECH_MARKER:
        return ""
    return text


def speaker_reference_blocks(references: Sequence[SpeakerReference]) -> list[dict[str, Any]]:
    """Content blocks introducing each reference voice, built once for all chunks.

    The first reference is the main speaker of the lesson. Each sample is
    preceded by a label naming the speaker, and the chunk itself is then
    introduced as the excerpt to transcribe (see transcribe_chunk).
    """
    blocks: list[dict[str, Any]] = []
    for index, reference in enumerate(references):
        role = "locuteur principal" if index == 0 else "autre locuteur"
        blocks.append(
            {"type": "text", "text": f"Référence vocale ({role}) : {reference.name}. Ne pas transcrire."}
        )
        blocks.append(
            {
                "type": "input_audio",
                "input_audio": {
                    "data": base64.b64encode(reference.data).decode("ascii"),
                    "format": reference.format,
                },
            }
        )
    return blocks


async def transcribe_chunk(
    llm: Any,
    prompt: str,
    chunk: AudioChunk,
    reference_blocks: Sequence[dict[str, Any]] = (),
) -> str:
    """Send one audio chunk to the model and return its transcript text.

    ``reference_blocks`` (from speaker_reference_blocks) go before the chunk;
    without them the message is just the chunk audio and the prompt.
    """
    if chunk.path is None:
        raise MultimodalTranscriptionError(f"Chunk {chunk.index} has no audio file")
    audio_b64 = base64.b64encode(await asyncio.to_thread(chunk.path.read_bytes)).decode("ascii")
    content: list[dict[str, Any]] = list(reference_blocks)
    if reference_blocks:
        content.append({"type": "text", "text": "Extrait à transcrire :"})
    content += [
        {"type": "input_audio", "input_audio": {"data": audio_b64, "format": CHUNK_AUDIO_FORMAT}},
        {"type": "text", "text": f"{prompt}\n\n{OUTPUT_INSTRUCTIONS}"},
    ]
    message = HumanMessage(content=content)
    response = await llm.ainvoke([message])
    if _finish_reason(response) in {"length", "max_tokens"}:
        raise ChunkOutputTruncatedError(
            f"Chunk {chunk.index} output was truncated (max_tokens={CHUNK_MAX_TOKENS})"
        )
    content = response.content if hasattr(response, "content") else response
    if isinstance(content, list):  # content blocks
        content = "".join(
            block.get("text", "") if isinstance(block, dict) else str(block) for block in content
        )
    return clean_chunk_text(str(content or ""))


async def transcribe_chunk_with_retry(
    llm: Any,
    prompt: str,
    chunk: AudioChunk,
    max_retries: int = MAX_RETRIES,
    reference_blocks: Sequence[dict[str, Any]] = (),
    fallback_llm: Any | None = None,
    on_fallback: Callable[[AudioChunk, str], None] | None = None,
) -> str:
    """Transcribe one chunk, with up to ``max_retries`` attempts (1 = no retry).

    When the model refuses the chunk through content moderation
    MODERATION_REFUSALS_BEFORE_FALLBACK times and a ``fallback_llm`` is given,
    the chunk is transcribed by the fallback model instead (with its own
    retries) and ``on_fallback`` is called with the refusal message.
    """
    if max_retries < 1:
        raise MultimodalTranscriptionError(f"max_retries must be >= 1, got {max_retries}")
    refusals = 0
    for attempt in range(max_retries):
        try:
            return await transcribe_chunk(llm, prompt, chunk, reference_blocks)
        except ChunkOutputTruncatedError:
            raise
        except Exception as exc:
            if is_content_refusal(exc):
                refusals += 1
                if fallback_llm is not None and refusals >= MODERATION_REFUSALS_BEFORE_FALLBACK:
                    reason = describe_llm_error(exc)
                    logger.warning(
                        "Chunk %s (%s-%s) refused by content moderation %s times, "
                        "using the fallback model preset",
                        chunk.index,
                        _format_clock(chunk.start),
                        _format_clock(chunk.end),
                        refusals,
                    )
                    if on_fallback is not None:
                        on_fallback(chunk, reason)
                    return await transcribe_chunk_with_retry(
                        fallback_llm, prompt, chunk, max_retries=max_retries, reference_blocks=reference_blocks
                    )
            if attempt == max_retries - 1:
                hint = (
                    " The chunk was refused by content moderation: set a fallback model preset "
                    "on the transcription configuration (Preferences > Transcription)."
                    if refusals and fallback_llm is None
                    else ""
                )
                raise MultimodalTranscriptionError(
                    f"Chunk {chunk.index} ({_format_clock(chunk.start)}-{_format_clock(chunk.end)}) "
                    f"failed after {max_retries} attempts: {describe_llm_error(exc)}{hint}"
                ) from exc
            if _is_rate_limit(exc):
                delay = min(INITIAL_RETRY_DELAY * (2**attempt), MAX_RETRY_DELAY)
                delay += delay * 0.1 * (2 * (time.time() % 1) - 1)  # ±10% jitter
            else:
                delay = INITIAL_RETRY_DELAY
            logger.warning(
                "Chunk %s (%s-%s) attempt %s/%s failed, retrying in %.1fs: %s",
                chunk.index,
                _format_clock(chunk.start),
                _format_clock(chunk.end),
                attempt + 1,
                max_retries,
                delay,
                describe_llm_error(exc),
            )
            await asyncio.sleep(delay)
    raise MultimodalTranscriptionError(f"Chunk {chunk.index} failed")  # unreachable


async def transcribe_chunks(
    llm: Any,
    prompt: str,
    chunks: list[AudioChunk],
    max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
    max_retries: int = MAX_RETRIES,
    speaker_references: Sequence[SpeakerReference] = (),
    fallback_llm: Any | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Transcribe all chunks concurrently: one segment per chunk with speech.

    Any chunk still failing after its ``max_retries`` attempts fails the whole
    transcription, rather than leaving a silent gap in the transcript.
    """
    semaphore = asyncio.Semaphore(max(1, max_concurrency))
    reference_blocks = speaker_reference_blocks(speaker_references)
    fallback_chunks: list[dict[str, Any]] = []
    completed = 0

    def _record_fallback(chunk: AudioChunk, reason: str) -> None:
        fallback_chunks.append(
            {"index": chunk.index, "start": round(chunk.start, 2), "end": round(chunk.end, 2), "reason": reason}
        )

    async def _run(chunk: AudioChunk) -> str:
        nonlocal completed
        async with semaphore:
            text = await transcribe_chunk_with_retry(
                llm,
                prompt,
                chunk,
                max_retries=max_retries,
                reference_blocks=reference_blocks,
                fallback_llm=fallback_llm,
                on_fallback=_record_fallback,
            )
        completed += 1
        if completed % 10 == 0 or completed == len(chunks):
            logger.info("Multimodal transcription: %s/%s chunks done", completed, len(chunks))
        return text

    texts = await asyncio.gather(*(_run(chunk) for chunk in chunks))
    segments = [
        {"start": round(chunk.start, 2), "end": round(chunk.end, 2), "text": text}
        for chunk, text in zip(chunks, texts)
        if text
    ]
    stats = {
        "chunks": len(chunks),
        "chunks_without_speech": len(chunks) - len(segments),
        "fallback_chunks": sorted(fallback_chunks, key=lambda item: item["index"]),
    }
    return segments, stats


# ── Audio file → transcript ───────────────────────────────────────────────────


@dataclass(frozen=True)
class AudioTranscription:
    """Result of the transcription of one audio file (before glossary and merge)."""

    segments: list[dict[str, Any]]
    duration: float
    silences_detected: int
    hard_cuts: int
    chunks: int
    chunks_without_speech: int
    # Chunks transcribed by the fallback model: {index, start, end, reason}.
    fallback_chunks: list[dict[str, Any]] = field(default_factory=list)

    def report(self) -> dict[str, Any]:
        """Statistics in the format of the task report / transcript metadata."""
        return {
            "audio_duration_seconds": round(self.duration, 2),
            "silences_detected": self.silences_detected,
            "hard_cuts": self.hard_cuts,
            "chunks": self.chunks,
            "chunks_without_speech": self.chunks_without_speech,
            "fallback_chunks": self.fallback_chunks,
        }


async def transcribe_audio_file(
    source: Path,
    llm: Any,
    prompt: str,
    *,
    work_dir: Path | None = None,
    min_seconds: float = MIN_CHUNK_SECONDS,
    target_seconds: float = TARGET_CHUNK_SECONDS,
    max_seconds: float = MAX_CHUNK_SECONDS,
    max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
    max_retries: int = MAX_RETRIES,
    speaker_references: Sequence[SpeakerReference] = (),
    fallback_llm: Any | None = None,
) -> AudioTranscription:
    """Transcribe a local audio file: silence analysis, cut into chunks, one LLM call per chunk.

    Independent of the DB and of the storage, so the bench runs exactly this
    code. The chunk files are written to a temporary directory (inside
    ``work_dir`` when given) and removed afterwards. Segments are timed by the
    chunk cut points; glossary rules and Hebrew merging are left to the caller.
    """
    if not 0 < min_seconds <= target_seconds <= max_seconds:
        raise MultimodalTranscriptionError(
            "Chunk lengths must satisfy 0 < min <= target <= max, got "
            f"{min_seconds} / {target_seconds} / {max_seconds}"
        )
    duration, silences = await asyncio.to_thread(analyze_audio, source)
    plan, hard_cuts = plan_chunks(duration, silences, min_seconds, target_seconds, max_seconds)
    with tempfile.TemporaryDirectory(prefix="chunks_", dir=work_dir) as chunk_dir:
        chunks = await asyncio.to_thread(split_audio, source, plan, Path(chunk_dir))
        logger.info(
            "Multimodal transcription of %s: %.1f min of audio, %s silences, %s chunks "
            "(%s hard cuts), concurrency %s",
            source.name,
            duration / 60,
            len(silences),
            len(chunks),
            hard_cuts,
            max_concurrency,
        )
        segments, stats = await transcribe_chunks(
            llm,
            prompt,
            chunks,
            max_concurrency=max_concurrency,
            max_retries=max_retries,
            speaker_references=speaker_references,
            fallback_llm=fallback_llm,
        )
    return AudioTranscription(
        segments=segments,
        duration=duration,
        silences_detected=len(silences),
        hard_cuts=hard_cuts,
        chunks=stats["chunks"],
        chunks_without_speech=stats["chunks_without_speech"],
        fallback_chunks=stats["fallback_chunks"],
    )


# ── Lesson pipeline ───────────────────────────────────────────────────────────


def is_multimodal_transcription_enabled(
    config: dict[str, Any] | None = None, prompt_type: str | None = None
) -> bool:
    """True when the selected transcription configuration (first one by default) is multimodal."""
    config = config if config is not None else load_config()
    return select_transcribe_prompt(config, prompt_type).get("mode") == "multimodal"


def correction_skip_reason(lesson: Any) -> str | None:
    """Why a correction task is unnecessary for this lesson, or None.

    True when the current transcript comes from a multimodal transcription
    configured with ``skip_correction``.
    """
    metadata = getattr(lesson, "transcript_metadata", None) or {}
    if metadata.get("mode") == "multimodal" and metadata.get("skip_correction"):
        return "Correction skipped: the transcript comes from a multimodal transcription configured without correction"
    return None


def _resolve_model_preset(session: Session, multimodal_config: dict[str, Any]) -> ModelPreset:
    preset_id = multimodal_config.get("model_preset_id")
    if preset_id is None:
        raise MultimodalTranscriptionError(
            "No model preset is configured for the transcription configuration "
            f"'{multimodal_config.get('name') or ''}' (Preferences > Transcription)"
        )
    return _load_audio_preset(session, int(preset_id))


def _resolve_fallback_preset(session: Session, multimodal_config: dict[str, Any]) -> ModelPreset | None:
    """The preset for chunks refused by the main model, or None when not configured."""
    preset_id = multimodal_config.get("fallback_model_preset_id")
    if preset_id is None or preset_id == multimodal_config.get("model_preset_id"):
        return None
    return _load_audio_preset(session, int(preset_id), role="fallback ")


def _load_audio_preset(session: Session, preset_id: int, role: str = "") -> ModelPreset:
    preset = session.get(ModelPreset, preset_id)
    if preset is None:
        raise MultimodalTranscriptionError(f"{role.capitalize()}Model preset {preset_id} for multimodal transcription not found")
    if not preset.supports_audio_input:
        raise MultimodalTranscriptionError(f"Model preset '{preset.name}' does not accept audio input")
    if (preset.provider or "").lower() not in {"openai", "openrouter"}:
        raise MultimodalTranscriptionError(
            f"Provider '{preset.provider}' is not supported for audio input (use OpenAI or OpenRouter)"
        )
    return preset


def transcribe_lesson_multimodal(
    lesson_id: int,
    session: Session,
    max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
    use_flex: bool = False,
    prompt_type: str | None = None,
) -> dict[str, Any]:
    """Transcribe a lesson with a multimodal transcription configuration and save it.

    ``prompt_type`` names the configuration (Preferences > Transcription); the
    first one is used when it is missing or unknown.

    Raises MultimodalTranscriptionError (or the underlying error) on failure,
    so the task error explains what went wrong. Returns a report for the task
    result.
    """
    lesson = session.get(Lesson, lesson_id)
    if not lesson:
        raise MultimodalTranscriptionError(f"Lesson {lesson_id} not found")
    if not s3_enabled():
        raise MultimodalTranscriptionError("S3 storage is not configured")

    config = load_config()
    multimodal_config = select_transcribe_prompt(config, prompt_type)
    preset = _resolve_model_preset(session, multimodal_config)
    language = (config.get("transcribe") or {}).get("language") or "fr"
    prompt = (multimodal_config.get("text") or "").strip() or DEFAULT_PROMPT
    hebrew_mode = parse_hebrew_mode(multimodal_config.get("hebrew_mode") or HebrewMode.NATIVE.value)
    skip_correction = bool(multimodal_config.get("skip_correction", True))
    add_glossary_terms = bool(multimodal_config.get("add_glossary_terms", True))

    fallback_preset = _resolve_fallback_preset(session, multimodal_config)

    def _chunk_llm(model_preset: ModelPreset) -> Any:
        return get_llm_model(
            provider=model_preset.provider,
            model=model_preset.model_id,
            temperature=model_preset.temperature,
            max_tokens=CHUNK_MAX_TOKENS,
            thinking_mode=model_preset.thinking_mode or None,
            use_flex=use_flex,
        )

    llm = _chunk_llm(preset)
    fallback_llm = _chunk_llm(fallback_preset) if fallback_preset else None

    speakers, speakers_is_default = get_lesson_speakers(session, lesson_id, with_voice_samples=True)
    speaker_references = [
        SpeakerReference(name=s.name, data=s.voice_sample, format=s.voice_sample_format or CHUNK_AUDIO_FORMAT)
        for s in speakers
        if s.voice_sample
    ]
    if speakers and not speaker_references:
        logger.info("Lesson %s: no voice sample for its speakers, transcribing without references", lesson_id)

    started = time.time()
    with tempfile.TemporaryDirectory(prefix=f"lesson_{lesson_id}_") as tmp:
        tmp_dir = Path(tmp)
        source = tmp_dir / f"source{Path(lesson.filename or '').suffix or '.mp3'}"
        audio_key = get_audio_object_key(lesson_id, lesson.filename)
        audio_bytes = download_audio_bytes(audio_key)
        source.write_bytes(audio_bytes)
        audio_size_mb = len(audio_bytes) / (1024 * 1024)
        del audio_bytes

        logger.info(
            "Lesson %s: %.1f MB of audio, model %s/%s",
            lesson_id,
            audio_size_mb,
            preset.provider,
            preset.model_id,
        )
        result = asyncio.run(
            transcribe_audio_file(
                source,
                llm,
                prompt,
                work_dir=tmp_dir,
                max_concurrency=max_concurrency,
                speaker_references=speaker_references,
                fallback_llm=fallback_llm,
            )
        )

    duration = result.duration
    glossary_rules = load_glossary_rules(session)
    segments, glossary_report = apply_glossary_to_segments_with_report(result.segments, glossary_rules)
    segments_before_merge = len(segments)
    if hebrew_mode == HebrewMode.NATIVE:
        segments = merge_hebrew_segments(segments)

    lesson.transcript = segments
    lesson.duration = duration
    lesson.set_transcript_metadata(
        TranscriptMetadata(provider=preset.provider, model=preset.model_id, language=language)
    )
    report: dict[str, Any] = {
        "mode": "multimodal",
        "prompt_type": multimodal_config.get("name"),
        "model_preset_id": preset.id,
        "fallback_model_preset_id": fallback_preset.id if fallback_preset else None,
        "hebrew_mode": hebrew_mode.value,
        "skip_correction": skip_correction,
        "add_glossary_terms": add_glossary_terms,
        "speakers": [s.name for s in speakers],
        "speakers_is_default": speakers_is_default,
        "speaker_references": [r.name for r in speaker_references],
        **result.report(),
        "segments_before_merge": segments_before_merge,
        "segments": len(segments),
        "elapsed_seconds": round(time.time() - started, 1),
    }
    lesson.transcript_metadata = {
        **(lesson.transcript_metadata or {}),
        **report,
        "glossary_replacements": glossary_report,
    }
    session.add(lesson)
    session.commit()
    update_content(
        session=session,
        lesson_id=lesson_id,
        content_type=ContentType.CORRECTED_TRANSCRIPT,
        new_content=segments,
        actor=None,
        source=VersionSource.PIPELINE,
        change_summary="Multimodal transcription refresh",
        hebrew_mode=hebrew_mode,
    )
    session.commit()

    if add_glossary_terms:
        # After the transcript is saved: a glossary failure must not lose it.
        try:
            created, glossary_task_id = add_new_hebrew_terms(session, segments, encode_id(lesson_id))
            report["new_glossary_entries"] = len(created)
            report["glossary_completion_task_id"] = glossary_task_id
        except Exception as exc:
            logger.error("Lesson %s: adding new glossary terms failed: %s", lesson_id, exc, exc_info=True)
            session.rollback()
            report["glossary_error"] = str(exc)
        lesson = session.get(Lesson, lesson_id)
        lesson.transcript_metadata = {
            **(lesson.transcript_metadata or {}),
            **{k: report[k] for k in ("new_glossary_entries", "glossary_error") if k in report},
        }
        session.add(lesson)
        session.commit()

    logger.info(
        "Lesson %s multimodal transcription done: %s segments from %s chunks in %.1fs",
        lesson_id,
        len(segments),
        result.chunks,
        time.time() - started,
    )
    return report
