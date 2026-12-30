"""Tests for multimodal (LLM) transcription: chunking, output parsing, pipeline."""

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite://")

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import crud
from app.config import normalize_config
from app.models import Lesson, ModelPreset
from app.models.glossary import GlossaryEntry
from app.services.transcription import multimodal_transcribe as mt
from app.services.transcription.multimodal_transcribe import AudioChunk
from app.services.transcription import speakers as speaker_service
from app.services.transcription.lesson_speakers import set_lesson_speakers

HAS_FFMPEG = shutil.which("ffmpeg") is not None or bool(os.environ.get("FFMPEG_BINARY"))


# ── Chunk planning ────────────────────────────────────────────────────────────


def _assert_valid_plan(plan: list[tuple[float, float]], duration: float) -> None:
    assert plan[0][0] == 0
    assert plan[-1][1] == pytest.approx(duration)
    for (_, end), (next_start, _) in zip(plan, plan[1:]):
        assert end == next_start  # contiguous: no audio lost
    for start, end in plan:
        assert end - start <= mt.MAX_CHUNK_SECONDS + 1e-6


def test_plan_cuts_on_silences_closest_to_target() -> None:
    # 1 s silences every 26 s (midpoints 25.5, 51.5, 77.5, ...)
    duration = 200.0
    silences = [(25.0 + 26 * k, 26.0 + 26 * k) for k in range(7)]
    plan, hard_cuts = mt.plan_chunks(duration, silences)
    assert plan == [(0.0, 51.5), (51.5, 103.5), (103.5, 155.5), (155.5, 200.0)]
    assert hard_cuts == 0
    _assert_valid_plan(plan, duration)


def test_plan_prefers_longer_silence_near_target() -> None:
    silences = [(59.9, 60.0), (55.0, 56.5)]  # tiny pause at 60 s, long one at 55.75 s
    plan, _ = mt.plan_chunks(150.0, silences)
    assert plan[0] == (0.0, 55.75)


def test_plan_hard_cuts_when_no_silence_in_window() -> None:
    plan, hard_cuts = mt.plan_chunks(150.0, [(5.0, 6.0)])
    assert plan[0] == (0.0, 60.0)
    assert hard_cuts >= 1
    _assert_valid_plan(plan, 150.0)


def test_plan_never_leaves_a_tail_shorter_than_min() -> None:
    # Remaining 90 s: a cut at 75 s would leave 15 s; the cut must keep >= 20 s.
    plan, _ = mt.plan_chunks(90.0, [(74.5, 75.5), (59.5, 60.5)])
    assert plan == [(0.0, 60.0), (60.0, 90.0)]


def test_plan_short_audio_is_a_single_chunk() -> None:
    assert mt.plan_chunks(45.0, [(10.0, 11.0)]) == ([(0.0, 45.0)], 0)
    assert mt.plan_chunks(0.0, []) == ([], 0)


def test_parse_silencedetect_output() -> None:
    stderr = (
        "  Duration: 01:02:03.50, start: 0.000000, bitrate: 64 kb/s\n"
        "[silencedetect @ 0x1] silence_start: 12.5\n"
        "[silencedetect @ 0x1] silence_end: 13.25 | silence_duration: 0.75\n"
        "[silencedetect @ 0x1] silence_start: 3720\n"
    )
    duration, silences = mt.parse_silencedetect_output(stderr)
    assert duration == pytest.approx(3723.5)
    assert silences == [(12.5, 13.25), (3720.0, 3723.5)]


# ── Model calls ───────────────────────────────────────────────────────────────


def test_clean_chunk_text() -> None:
    assert mt.clean_chunk_text("  Bonjour à tous.\n\nOn parle de תְּשׁוּבָה. ") =="Bonjour à tous. On parle de תְּשׁוּבָה."
    assert mt.clean_chunk_text("NONE") == ""
    assert mt.clean_chunk_text("none.") == ""
    assert mt.clean_chunk_text("   ") == ""


def test_audio_is_sent_as_input_audio_on_the_wire(tmp_path: Path) -> None:
    """OpenRouter silently ignores audio blocks not in the OpenAI ``input_audio``
    format (the model then invents a transcript). Checks the HTTP body really
    sent by ChatOpenAI, after LangChain's own message conversions."""
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "x", "object": "chat.completion", "created": 0, "model": "qwen/qwen3.8-omni-flash",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Bonjour"}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 5, "total_tokens": 1005},
        })

    llm = ChatOpenAI(
        api_key="test", base_url="https://openrouter.ai/api/v1", model="qwen/qwen3.8-omni-flash",
        temperature=0, max_retries=0, http_async_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    (path := tmp_path / "c.mp3").write_bytes(b"audio")

    text = asyncio.run(mt.transcribe_chunk(llm, "Transcris", AudioChunk(0, 0.0, 60.0, path)))

    assert text == "Bonjour"
    audio_block, text_block = sent[0]["messages"][0]["content"]
    assert audio_block == {"type": "input_audio", "input_audio": {"data": "YXVkaW8=", "format": "mp3"}}
    assert text_block["type"] == "text"


def test_speaker_references_are_sent_before_the_chunk(tmp_path: Path) -> None:
    """Each reference voice is labelled and sent as input_audio before the chunk."""
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "x", "object": "chat.completion", "created": 0, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Bonjour"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })

    llm = ChatOpenAI(
        api_key="test", base_url="https://openrouter.ai/api/v1", model="m",
        temperature=0, max_retries=0, http_async_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    (path := tmp_path / "c.mp3").write_bytes(b"audio")
    blocks = mt.speaker_reference_blocks(
        [mt.SpeakerReference("Rav A", b"rav"), mt.SpeakerReference("Invité", b"guest")]
    )

    asyncio.run(mt.transcribe_chunk(llm, "Transcris", AudioChunk(0, 0.0, 60.0, path), blocks))

    content = sent[0]["messages"][0]["content"]
    assert [block["type"] for block in content] == [
        "text", "input_audio", "text", "input_audio", "text", "input_audio", "text",
    ]
    assert "locuteur principal" in content[0]["text"] and "Rav A" in content[0]["text"]
    assert content[1]["input_audio"] == {"data": "cmF2", "format": "mp3"}
    assert "autre locuteur" in content[2]["text"] and "Invité" in content[2]["text"]
    assert content[4]["text"] == "Extrait à transcrire :"
    assert content[5]["input_audio"]["data"] == "YXVkaW8="
    assert content[6]["text"].startswith("Transcris")


class _FakeLLM:
    """Answers each chunk with a short French text containing a Hebrew word."""

    def __init__(self, fail_first: int = 0, silent_chunks: int = 0) -> None:
        self.calls = 0
        self.in_flight = 0
        self.max_in_flight = 0
        self.fail_first = fail_first
        self.silent_chunks = silent_chunks
        self.messages = []

    async def ainvoke(self, messages):
        self.calls += 1
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0.01)
            if self.calls <= self.fail_first:
                raise RuntimeError("temporary error")
            self.messages.append(messages)
            if len(self.messages) <= self.silent_chunks:
                return AIMessage(content="NONE")
            return AIMessage(content="On parle de la\nתְּשׁוּבָה gedola",response_metadata={"finish_reason": "stop"})
        finally:
            self.in_flight -= 1


def _chunks(tmp_path: Path, count: int) -> list[AudioChunk]:
    chunks = []
    for index in range(count):
        path = tmp_path / f"c{index}.mp3"
        path.write_bytes(b"audio")
        chunks.append(AudioChunk(index=index, start=index * 60.0, end=(index + 1) * 60.0, path=path))
    return chunks


def test_transcribe_chunks_one_segment_per_chunk_with_bounded_concurrency(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0.0)
    llm = _FakeLLM(fail_first=1)

    segments, stats = asyncio.run(mt.transcribe_chunks(llm, "Transcris", _chunks(tmp_path, 12), max_concurrency=3))

    assert llm.max_in_flight <= 3
    assert len(segments) == 12
    assert segments[:2] == [
        {"start": 0.0, "end": 60.0, "text": "On parle de la תְּשׁוּבָה gedola"},
        {"start": 60.0, "end": 120.0, "text": "On parle de la תְּשׁוּבָה gedola"},
    ]
    assert stats == {"chunks": 12, "chunks_without_speech": 0, "fallback_chunks": []}
    audio_block, text_block = llm.messages[0][0].content
    assert audio_block == {"type": "input_audio", "input_audio": {"data": "YXVkaW8=", "format": "mp3"}}
    assert text_block["text"] == f"Transcris\n\n{mt.OUTPUT_INSTRUCTIONS}"


def test_chunks_without_speech_give_no_segment(tmp_path: Path) -> None:
    segments, stats = asyncio.run(mt.transcribe_chunks(_FakeLLM(silent_chunks=1), "p", _chunks(tmp_path, 3), max_concurrency=1))
    assert [s["start"] for s in segments] == [60.0, 120.0]
    assert stats == {"chunks": 3, "chunks_without_speech": 1, "fallback_chunks": []}


def test_truncated_output_is_not_retried(tmp_path: Path) -> None:
    class _TruncatingLLM:
        calls = 0

        async def ainvoke(self, messages):
            self.calls += 1
            return AIMessage(content="...", response_metadata={"finish_reason": "length"})

    llm = _TruncatingLLM()
    with pytest.raises(mt.ChunkOutputTruncatedError):
        asyncio.run(mt.transcribe_chunks(llm, "p", _chunks(tmp_path, 1)))
    assert llm.calls == 1


def test_chunk_failing_all_retries_fails_the_transcription(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0.0)
    with pytest.raises(mt.MultimodalTranscriptionError, match="failed after 5 attempts"):
        asyncio.run(mt.transcribe_chunks(_FakeLLM(fail_first=100), "p", _chunks(tmp_path, 1)))


def test_max_retries_is_respected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0.0)
    llm = _FakeLLM(fail_first=100)
    with pytest.raises(mt.MultimodalTranscriptionError, match="failed after 1 attempts"):
        asyncio.run(mt.transcribe_chunks(llm, "p", _chunks(tmp_path, 1), max_retries=1))
    assert llm.calls == 1

    llm = _FakeLLM(fail_first=2)
    segments, _ = asyncio.run(mt.transcribe_chunks(llm, "p", _chunks(tmp_path, 1), max_retries=3))
    assert llm.calls == 3 and len(segments) == 1


def test_max_retries_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(mt.MultimodalTranscriptionError, match="max_retries"):
        asyncio.run(mt.transcribe_chunks(_FakeLLM(), "p", _chunks(tmp_path, 1), max_retries=0))


def _fake_ffmpeg(monkeypatch, duration: float, silences: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """Replace the ffmpeg steps; returns the list of plans given to split_audio."""
    plans: list[list[tuple[float, float]]] = []

    def split(source: Path, plan: list[tuple[float, float]], out_dir: Path) -> list[AudioChunk]:
        plans.append(plan)
        chunks = []
        for index, (start, end) in enumerate(plan):
            path = out_dir / f"chunk_{index:04d}.mp3"
            path.write_bytes(b"audio")
            chunks.append(AudioChunk(index, start, end, path))
        return chunks

    monkeypatch.setattr(mt, "analyze_audio", lambda _path: (duration, silences))
    monkeypatch.setattr(mt, "split_audio", split)
    return plans


def test_transcribe_audio_file_forwards_chunk_lengths(tmp_path: Path, monkeypatch) -> None:
    silences = [(25.0 + 26 * k, 26.0 + 26 * k) for k in range(7)]  # midpoints 25.5, 51.5, ...
    plans = _fake_ffmpeg(monkeypatch, 200.0, silences)
    source = tmp_path / "lesson.mp3"
    source.write_bytes(b"audio")

    default = asyncio.run(mt.transcribe_audio_file(source, _FakeLLM(), "p", work_dir=tmp_path))
    short = asyncio.run(
        mt.transcribe_audio_file(
            source, _FakeLLM(), "p", work_dir=tmp_path, min_seconds=10, target_seconds=25, max_seconds=30
        )
    )

    assert plans[0] == mt.plan_chunks(200.0, silences)[0]
    assert plans[1] == mt.plan_chunks(200.0, silences, 10, 25, 30)[0]
    assert short.chunks == len(plans[1]) > default.chunks
    assert [(s["start"], s["end"]) for s in default.segments] == plans[0]


def test_transcribe_audio_file_rejects_inconsistent_chunk_lengths(tmp_path: Path) -> None:
    with pytest.raises(mt.MultimodalTranscriptionError, match="min <= target <= max"):
        asyncio.run(mt.transcribe_audio_file(tmp_path / "x.mp3", _FakeLLM(), "p", min_seconds=70, target_seconds=60))


def test_correction_skip_reason() -> None:
    assert mt.correction_skip_reason(Lesson(transcript_metadata={"mode": "multimodal", "skip_correction": True}))
    assert mt.correction_skip_reason(Lesson(transcript_metadata={"mode": "multimodal", "skip_correction": False})) is None
    assert mt.correction_skip_reason(Lesson(transcript_metadata={"provider": "deepgram"})) is None
    assert mt.correction_skip_reason(Lesson(transcript_metadata=None)) is None


# ── ffmpeg (real binary) ──────────────────────────────────────────────────────


def _make_test_audio(path: Path, duration: int = 200) -> None:
    """440 Hz tone with a 1 s silence every 26 s."""
    subprocess.run(
        [
            mt.ffmpeg_executable(), "-hide_banner", "-loglevel", "error", "-f", "lavfi",
            "-i", f"aevalsrc='if(lt(mod(t,26),25),0.5*sin(2*PI*440*t),0)':s=16000:d={duration}",
            "-c:a", "libmp3lame", "-b:a", "32k", str(path),
        ],
        check=True,
    )


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_analyze_and_split_real_audio(tmp_path: Path) -> None:
    source = tmp_path / "lesson.mp3"
    _make_test_audio(source)

    duration, silences = mt.analyze_audio(source)
    assert duration == pytest.approx(200, abs=0.2)
    assert len(silences) == 7

    plan, hard_cuts = mt.plan_chunks(duration, silences)
    assert hard_cuts == 0
    assert [round(end) for _, end in plan[:-1]] == [52, 104, 156]

    out_dir = tmp_path / "chunks"
    out_dir.mkdir()
    chunks = mt.split_audio(source, plan, out_dir)
    assert len(chunks) == len(plan)
    for chunk in chunks:
        chunk_duration, _ = mt.analyze_audio(chunk.path)
        assert chunk_duration == pytest.approx(chunk.duration, abs=0.3)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_transcribe_audio_file_real_audio(tmp_path: Path) -> None:
    source = tmp_path / "lesson.mp3"
    _make_test_audio(source)
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    # One call at a time: the fake LLM silences the first chunk it receives, which must be chunk 0.
    result = asyncio.run(mt.transcribe_audio_file(source, _FakeLLM(silent_chunks=1), "p", work_dir=work_dir, max_concurrency=1))

    assert result.duration == pytest.approx(200, abs=0.2)
    assert (result.silences_detected, result.hard_cuts, result.chunks, result.chunks_without_speech) == (7, 0, 4, 1)
    assert [round(s["start"]) for s in result.segments] == [52, 104, 156]  # first chunk silent
    assert result.report() == {
        "audio_duration_seconds": round(result.duration, 2),
        "silences_detected": 7,
        "hard_cuts": 0,
        "chunks": 4,
        "chunks_without_speech": 1,
        "fallback_chunks": [],
    }
    assert list(work_dir.iterdir()) == []  # chunk files removed


# ── Full lesson pipeline (SQLite, fake LLM and storage) ───────────────────────


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _setup_lesson(session: Session, *, supports_audio: bool = True) -> tuple[Lesson, ModelPreset]:
    preset = crud.create_model_preset(
        session, name="Gemini", provider="openrouter", model_id="google/gemini-2.5-flash",
        supports_audio_input=supports_audio,
    )
    lesson = Lesson(title="Techouva", filename="lesson.mp3", transcript=[], status="draft")
    session.add(lesson)
    session.commit()
    session.refresh(lesson)
    return lesson, preset


def _patch_pipeline(monkeypatch, tmp_path: Path, preset_id: int, llm, **multimodal) -> None:
    audio = tmp_path / "source.mp3"
    _make_test_audio(audio, duration=130)
    config = normalize_config(
        {"transcribe": {"prompts": [{"name": "Default", "mode": "multimodal", "model_preset_id": preset_id, **multimodal}]}}
    )
    monkeypatch.setattr(mt, "load_config", lambda: config)
    monkeypatch.setattr(mt, "s3_enabled", lambda: True)
    monkeypatch.setattr(mt, "download_audio_bytes", lambda _key: audio.read_bytes())
    monkeypatch.setattr(mt, "get_llm_model", lambda **_kwargs: llm)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_transcribe_lesson_multimodal_saves_transcript_and_glossary_terms(
    session: Session, tmp_path: Path, monkeypatch
) -> None:
    lesson, preset = _setup_lesson(session)
    _patch_pipeline(monkeypatch, tmp_path, preset.id, _FakeLLM())

    report = mt.transcribe_lesson_multimodal(lesson.id, session, max_concurrency=2)

    session.refresh(lesson)
    assert report["chunks"] == 2  # 130 s cut on the silence at 51.5 s
    assert lesson.duration == pytest.approx(130, abs=0.2)
    # One segment per chunk, timed by the silence cut.
    assert [(s["start"], s["end"]) for s in lesson.transcript] == [(0.0, 51.5), (51.5, pytest.approx(130, abs=0.2))]
    assert lesson.corrected_transcript == lesson.transcript
    assert lesson.transcript_metadata["mode"] == "multimodal"
    assert lesson.transcript_metadata["provider"] == "openrouter"
    assert lesson.transcript_metadata["hebrew_mode"] == "native"
    assert mt.correction_skip_reason(lesson)
    # add_glossary_terms (default true): the Hebrew word was added to the glossary.
    entries = session.exec(select(GlossaryEntry)).all()
    assert [entry.hebrew for entry in entries] == ["תְּשׁוּבָה"]
    assert report["new_glossary_entries"] == 1
    # Report format unchanged by the transcribe_audio_file refactor.
    assert {
        "audio_duration_seconds", "silences_detected", "hard_cuts", "chunks", "chunks_without_speech",
        "segments_before_merge", "segments", "elapsed_seconds",
    } <= report.keys()
    assert (report["silences_detected"], report["hard_cuts"], report["chunks_without_speech"]) == (5, 0, 0)
    assert lesson.transcript_metadata["chunks"] == 2


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_glossary_terms_not_added_when_disabled(session: Session, tmp_path: Path, monkeypatch) -> None:
    lesson, preset = _setup_lesson(session)
    _patch_pipeline(monkeypatch, tmp_path, preset.id, _FakeLLM(), add_glossary_terms=False, skip_correction=False)

    report = mt.transcribe_lesson_multimodal(lesson.id, session)

    session.refresh(lesson)
    assert session.exec(select(GlossaryEntry)).all() == []
    assert "new_glossary_entries" not in report
    assert mt.correction_skip_reason(lesson) is None


def test_rejects_preset_without_audio_support(session: Session, tmp_path: Path, monkeypatch) -> None:
    lesson, preset = _setup_lesson(session, supports_audio=False)
    config = normalize_config({"transcribe": {"prompts": [{"mode": "multimodal", "model_preset_id": preset.id}]}})
    monkeypatch.setattr(mt, "load_config", lambda: config)
    monkeypatch.setattr(mt, "s3_enabled", lambda: True)
    with pytest.raises(mt.MultimodalTranscriptionError, match="does not accept audio"):
        mt.transcribe_lesson_multimodal(lesson.id, session)


def test_rejects_missing_preset(session: Session, monkeypatch) -> None:
    lesson, _ = _setup_lesson(session)
    config = normalize_config({"transcribe": {"prompts": [{"mode": "multimodal"}]}})
    monkeypatch.setattr(mt, "load_config", lambda: config)
    monkeypatch.setattr(mt, "s3_enabled", lambda: True)
    with pytest.raises(mt.MultimodalTranscriptionError, match="No model preset"):
        mt.transcribe_lesson_multimodal(lesson.id, session)


def _add_speaker(session: Session, name: str, sample: bytes | None) -> int:
    speaker = speaker_service.create_speaker(session, name)
    if sample is not None:
        speaker.voice_sample, speaker.voice_sample_format, speaker.voice_sample_size = sample, "mp3", len(sample)
        session.add(speaker)
        session.commit()
    return speaker.id


def _reference_audio(messages) -> list[str]:
    """Base64 data of the reference audio blocks of one call (all but the last audio)."""
    audio = [b["input_audio"]["data"] for b in messages[0].content if b["type"] == "input_audio"]
    return audio[:-1]


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_lesson_speakers_voice_samples_are_sent_with_every_chunk(
    session: Session, tmp_path: Path, monkeypatch
) -> None:
    lesson, preset = _setup_lesson(session)
    _add_speaker(session, "Default", b"default")
    rav = _add_speaker(session, "Rav", b"rav")
    no_sample = _add_speaker(session, "Public", None)
    set_lesson_speakers(session, lesson.id, [no_sample, rav])
    session.commit()
    llm = _FakeLLM()
    _patch_pipeline(monkeypatch, tmp_path, preset.id, llm)

    report = mt.transcribe_lesson_multimodal(lesson.id, session, max_concurrency=1)

    assert len(llm.messages) == 2
    assert all(_reference_audio(m) == ["cmF2"] for m in llm.messages)  # b"rav"
    assert report["speakers"] == ["Rav", "Public"]
    assert report["speakers_is_default"] is False
    assert report["speaker_references"] == ["Rav"]


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_lesson_without_speakers_uses_default_speaker_sample(
    session: Session, tmp_path: Path, monkeypatch
) -> None:
    lesson, preset = _setup_lesson(session)
    _add_speaker(session, "Rav", b"rav")
    llm = _FakeLLM()
    _patch_pipeline(monkeypatch, tmp_path, preset.id, llm)

    report = mt.transcribe_lesson_multimodal(lesson.id, session, max_concurrency=1)

    assert all(_reference_audio(m) == ["cmF2"] for m in llm.messages)
    assert report["speakers_is_default"] is True
    assert report["speaker_references"] == ["Rav"]


def test_describe_llm_error_includes_openrouter_provider_details() -> None:
    import openai

    request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    error = openai.BadRequestError(
        "Error code: 400 - Provider returned error",
        response=httpx.Response(400, request=request),
        body={
            "message": "Provider returned error",
            "code": 400,
            "metadata": {"provider_name": "Alibaba", "raw": '{"error": {"message": "audio\n decode failed"}}'},
        },
    )
    assert mt.describe_llm_error(error) == (
        'Error code: 400 - Provider returned error (provider=Alibaba, raw={"error": {"message": "audio decode failed"}})'
    )
    assert mt.describe_llm_error(RuntimeError("boom")) == "boom"


# ── Content-moderation fallback ───────────────────────────────────────────────


def _moderation_error() -> Exception:
    import openai

    request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    return openai.BadRequestError(
        "Error code: 400 - Provider returned error",
        response=httpx.Response(400, request=request),
        body={
            "message": "Provider returned error",
            "metadata": {
                "provider_name": "Alibaba",
                "raw": 'data: {"error":{"code":"data_inspection_failed","message":"Input audio data may contain inappropriate content."}}',
            },
        },
    )


class _RefusingLLM:
    """Refuses every call (or a given error) and counts the calls."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls = 0
        self.error = error

    async def ainvoke(self, messages):
        self.calls += 1
        raise self.error or _moderation_error()


def test_is_content_refusal() -> None:
    assert mt.is_content_refusal(_moderation_error())
    assert not mt.is_content_refusal(RuntimeError("Error code: 400 - Provider returned error"))


def test_refused_chunk_goes_to_the_fallback_model(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0)
    refusing, fallback = _RefusingLLM(), _FakeLLM()
    fallbacks = []

    text = asyncio.run(mt.transcribe_chunk_with_retry(
        refusing, "p", _chunks(tmp_path, 1)[0], fallback_llm=fallback,
        on_fallback=lambda chunk, reason: fallbacks.append((chunk.index, reason)),
    ))

    assert refusing.calls == mt.MODERATION_REFUSALS_BEFORE_FALLBACK
    assert fallback.calls == 1 and text.startswith("On parle de la")
    assert fallbacks[0][0] == 0 and "data_inspection_failed" in fallbacks[0][1]


def test_other_errors_do_not_use_the_fallback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0)
    failing, fallback = _RefusingLLM(RuntimeError("upstream timeout")), _FakeLLM()
    with pytest.raises(mt.MultimodalTranscriptionError, match="upstream timeout"):
        asyncio.run(mt.transcribe_chunk_with_retry(failing, "p", _chunks(tmp_path, 1)[0], fallback_llm=fallback))
    assert failing.calls == mt.MAX_RETRIES and fallback.calls == 0


def test_refusal_without_fallback_fails_with_a_hint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0)
    with pytest.raises(mt.MultimodalTranscriptionError, match="set a fallback model preset"):
        asyncio.run(mt.transcribe_chunk_with_retry(_RefusingLLM(), "p", _chunks(tmp_path, 1)[0]))


def test_transcribe_chunks_reports_fallback_chunks(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0)

    class _RefusesChunk1(_FakeLLM):
        async def ainvoke(self, messages):
            audio = [b for b in messages[0].content if b["type"] == "input_audio"][-1]["input_audio"]["data"]
            if audio == "Y2h1bmsx":  # b"chunk1"
                raise _moderation_error()
            return await super().ainvoke(messages)

    chunks = _chunks(tmp_path, 3)
    chunks[1].path.write_bytes(b"chunk1")
    segments, stats = asyncio.run(mt.transcribe_chunks(_RefusesChunk1(), "p", chunks, fallback_llm=_FakeLLM()))

    assert len(segments) == 3
    assert [(c["index"], c["start"], c["end"]) for c in stats["fallback_chunks"]] == [(1, 60.0, 120.0)]


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_lesson_pipeline_uses_the_fallback_preset(session: Session, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0)
    lesson, preset = _setup_lesson(session)
    fallback_preset = crud.create_model_preset(
        session, name="Gemini fallback", provider="openrouter", model_id="google/gemini-3-flash",
        supports_audio_input=True,
    )
    _patch_pipeline(monkeypatch, tmp_path, preset.id, None, fallback_model_preset_id=fallback_preset.id)
    fallback_llm = _FakeLLM()
    monkeypatch.setattr(
        mt, "get_llm_model",
        lambda **kwargs: fallback_llm if kwargs["model"] == "google/gemini-3-flash" else _RefusingLLM(),
    )

    report = mt.transcribe_lesson_multimodal(lesson.id, session, max_concurrency=1)

    assert report["fallback_model_preset_id"] == fallback_preset.id
    assert [c["index"] for c in report["fallback_chunks"]] == [0, 1]
    assert fallback_llm.calls == 2
    session.refresh(lesson)
    assert len(lesson.transcript) == 2


def test_fallback_preset_must_accept_audio(session: Session, tmp_path: Path, monkeypatch) -> None:
    lesson, preset = _setup_lesson(session)
    text_only = crud.create_model_preset(session, name="Text", provider="openrouter", model_id="x")
    config = normalize_config({"transcribe": {"prompts": [
        {"mode": "multimodal", "model_preset_id": preset.id, "fallback_model_preset_id": text_only.id},
    ]}})
    monkeypatch.setattr(mt, "load_config", lambda: config)
    monkeypatch.setattr(mt, "s3_enabled", lambda: True)
    with pytest.raises(mt.MultimodalTranscriptionError, match="'Text' does not accept audio"):
        mt.transcribe_lesson_multimodal(lesson.id, session)


def test_config_normalizes_fallback_preset_id() -> None:
    prompts = normalize_config({"transcribe": {"prompts": [
        {"mode": "multimodal", "fallback_model_preset_id": "7"},
        {"mode": "multimodal", "fallback_model_preset_id": "bad"},
        {"mode": "multimodal"},
    ]}})["transcribe"]["prompts"]
    assert [p["fallback_model_preset_id"] for p in prompts] == [7, None, None]
