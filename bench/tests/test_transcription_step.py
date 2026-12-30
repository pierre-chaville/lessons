"""Transcription step, phase 2: adapter (steps.transcription), audio pricing, planning, cache key,
config validation and cost of the runner. No network: the LLM is faked."""

import asyncio
import math
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from bench import audio, run, steps
from bench.dataset import LessonItem, Segment
from bench.steps import StepError

HAS_FFMPEG = shutil.which("ffmpeg") is not None or bool(os.environ.get("FFMPEG_BINARY"))
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")

PROMPT = "Transcris en écrivant l'hébreu en alphabet hébraïque."


# ── helpers ───────────────────────────────────────────────────────────────────


def make_lesson_audio(path: Path, seconds: int = 200) -> None:
    """440 Hz tone with a 1 s silence every 26 s: cut into 4 chunks (52 / 104 / 156 s)."""
    subprocess.run(
        [audio.ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", f"aevalsrc='if(lt(mod(t,26),25),0.5*sin(2*PI*440*t),0)':s=16000:d={seconds}",
         "-c:a", "libmp3lame", "-b:a", "32k", str(path)],
        check=True,
    )


def audio_item(tmp_path: Path, seconds: int = 200, audio_end: float | None = None) -> LessonItem:
    folder = tmp_path / "Lesson-MMO"
    folder.mkdir()
    make_lesson_audio(folder / "audio.mp3", seconds)
    return LessonItem(
        id="Lesson-MMO", kind="extracts", path=folder,
        corrected=[Segment(0, seconds - 5, "Alors on commence le verset dit תְּשׁוּבָה", 1)],
        audio_path=folder / "audio.mp3",
        audio_end=float(seconds) if audio_end is None else audio_end,  # no cut: nothing in results/
    )


class FakeAudioLLM:
    """Answers each chunk like OpenRouter: text, usage with audio tokens, optional reported cost."""

    def __init__(self, *, text: str = "Bonjour, on parle de שָׁלוֹם", cost: float | None = 0.001,
                 fail_on: int | set[int] | None = None, finish_reason: str = "stop") -> None:
        self.text, self.cost, self.fail_on, self.finish_reason = text, cost, fail_on, finish_reason
        self.calls = 0
        self.messages = []

    async def ainvoke(self, messages, **_kwargs):
        self.calls += 1
        await asyncio.sleep(0)
        if self.calls == self.fail_on or (isinstance(self.fail_on, set) and self.calls in self.fail_on):
            raise RuntimeError("502 upstream error")
        self.messages.append(messages)
        token_usage = {"prompt_tokens": 1000, "completion_tokens": 20}
        if self.cost is not None:
            token_usage["cost"] = self.cost
        return AIMessage(
            content=self.text,
            usage_metadata={"input_tokens": 1000, "output_tokens": 20, "total_tokens": 1020,
                            "input_token_details": {"audio": 900}},
            response_metadata={"finish_reason": self.finish_reason, "token_usage": token_usage},
        )


@pytest.fixture
def fake_llm(monkeypatch):
    import app.services.transcription.multimodal_transcribe as mt

    monkeypatch.setattr(mt, "INITIAL_RETRY_DELAY", 0.0)  # chunk retries without waiting
    holder = {}

    def install(**kwargs) -> FakeAudioLLM:
        llm = FakeAudioLLM(**kwargs)
        holder["params"] = None

        def build(provider, model, params, default_max_tokens):
            holder.update(provider=provider, model=model, params=params, max_tokens=default_max_tokens)
            return llm

        monkeypatch.setattr(steps, "_build_llm", build)
        return llm

    install.holder = holder
    return install


def transcribe(item: LessonItem, provider: str = "openrouter", **params) -> dict:
    return steps.transcription("", item=item, provider=provider, model="google/gemini-x", prompt=PROMPT,
                               params={"glossary": False, **params}, timeout=30)


# ── adapter ───────────────────────────────────────────────────────────────────


@needs_ffmpeg
def test_transcription_runs_the_app_code_on_the_audio(tmp_path: Path, fake_llm) -> None:
    llm = fake_llm()
    result = transcribe(audio_item(tmp_path), max_concurrency=2)

    lines = result["output"].splitlines()
    assert lines == [
        "- [0s - 52s] Bonjour, on parle de שָׁלוֹם",
        "- [52s - 1m 44s] Bonjour, on parle de שָׁלוֹם",
        "- [1m 44s - 2m 36s] Bonjour, on parle de שָׁלוֹם",
        "- [2m 36s - 3m 20s] Bonjour, on parle de שָׁלוֹם",
    ]
    assert llm.calls == 4
    audio_block, text_block = llm.messages[0][0].content
    assert audio_block["type"] == "input_audio"
    assert text_block["text"].startswith(PROMPT)  # + the app's OUTPUT_INSTRUCTIONS
    assert (result["tokens_in"], result["audio_tokens_in"], result["tokens_out"]) == (4000, 3600, 80)
    assert result["cost_usd"] == pytest.approx(0.004)  # reported by the provider
    meta = result["meta"]
    assert (meta["chunks"], meta["chunks_without_speech"], meta["hard_cuts"], meta["segments"]) == (4, 0, 0, 4)
    assert meta["audio_cut"] is False and meta["audio_end"] == pytest.approx(200, abs=0.2)
    assert meta["cost_reported_by_provider"] is True
    # max_tokens defaults to the app's per-chunk budget
    from app.services.transcription.multimodal_transcribe import CHUNK_MAX_TOKENS
    assert fake_llm.holder["max_tokens"] == CHUNK_MAX_TOKENS


@needs_ffmpeg
def test_chunk_lengths_are_step_params(tmp_path: Path, fake_llm) -> None:
    llm = fake_llm()
    result = transcribe(audio_item(tmp_path), min_chunk_s=10, target_chunk_s=26, max_chunk_s=30)
    assert result["meta"]["chunks"] == llm.calls > 4


@needs_ffmpeg
def test_cost_is_none_when_the_provider_does_not_report_it(tmp_path: Path, fake_llm) -> None:
    fake_llm(cost=None)
    result = transcribe(audio_item(tmp_path))
    assert result["cost_usd"] is None and result["meta"]["cost_reported_by_provider"] is False


@needs_ffmpeg
def test_failed_chunk_is_retried_alone(tmp_path: Path, fake_llm) -> None:
    llm = fake_llm(fail_on=2)
    result = transcribe(audio_item(tmp_path), max_concurrency=1)
    assert llm.calls == 5  # 4 chunks + 1 retry of the failed one, not the whole audio again
    assert len(result["output"].splitlines()) == 4
    assert result["meta"]["chunk_retries"] == 1
    assert "502 upstream error" in result["meta"]["chunk_retry_errors"][0]
    assert result["tokens_in"] == 4000


@needs_ffmpeg
def test_chunk_failing_every_attempt_fails_the_generation_with_its_tokens(tmp_path: Path, fake_llm) -> None:
    from app.services.transcription.multimodal_transcribe import MAX_RETRIES

    llm = fake_llm(fail_on=set(range(2, 2 + MAX_RETRIES)))  # every attempt of chunk 2
    with pytest.raises(StepError, match="LLM call") as info:
        transcribe(audio_item(tmp_path), max_concurrency=1)
    assert llm.calls == 1 + MAX_RETRIES
    assert info.value.retryable
    assert info.value.tokens_in == 1000 and info.value.audio_tokens_in == 900  # first chunk answered


@needs_ffmpeg
def test_truncated_chunk_is_not_retryable(tmp_path: Path, fake_llm) -> None:
    fake_llm(finish_reason="length")
    with pytest.raises(StepError, match="truncated") as info:
        transcribe(audio_item(tmp_path), max_concurrency=1)
    assert not info.value.retryable


@needs_ffmpeg
def test_no_speech_at_all_is_a_failure(tmp_path: Path, fake_llm) -> None:
    fake_llm(text="NONE")
    with pytest.raises(StepError, match="no speech transcribed"):
        transcribe(audio_item(tmp_path))


def test_provider_without_audio_input_is_rejected(fake_llm) -> None:
    fake_llm()
    item = LessonItem(id="x", kind="extracts", path=Path("."))
    with pytest.raises(StepError, match="does not accept audio") as info:
        transcribe(item, provider="anthropic")
    assert not info.value.retryable


@pytest.mark.parametrize("params, message", [
    ({"segments_per_group": 10}, "unknown params"),
    ({"min_chunk_s": 70, "target_chunk_s": 60}, "min_chunk_s <= target_chunk_s"),
])
def test_invalid_params_are_rejected(fake_llm, params: dict, message: str) -> None:
    fake_llm()
    item = LessonItem(id="x", kind="extracts", path=Path("."))
    with pytest.raises(StepError, match=message) as info:
        transcribe(item, **params)
    assert not info.value.retryable


def test_missing_audio_is_not_retryable(fake_llm) -> None:
    fake_llm()
    with pytest.raises(StepError, match="no audio file") as info:
        transcribe(LessonItem(id="x", kind="extracts", path=Path(".")))
    assert not info.value.retryable


def test_estimate_transcription() -> None:
    item = LessonItem(id="x", kind="extracts", path=Path("."), audio_end=600.0,
                      corrected=[Segment(0, 590, "mot " * 350, 1)])
    tokens_in, tokens_out = steps.estimate_transcription("", PROMPT, {}, item=item)
    from app.services.transcription.multimodal_transcribe import OUTPUT_INSTRUCTIONS
    per_chunk = steps.approx_tokens(PROMPT) + steps.approx_tokens(OUTPUT_INSTRUCTIONS) + 10
    assert tokens_in == 10 * per_chunk  # 600 s / 60 s target
    assert tokens_out == steps.approx_tokens(("mot " * 350).strip())
    # Without gold: from the duration
    item.corrected = None
    assert steps.estimate_transcription("", PROMPT, {"target_chunk_s": 30}, item=item) == (
        20 * per_chunk, math.ceil(600 * 3.5))


# ── pricing ───────────────────────────────────────────────────────────────────


def test_compute_cost_with_audio_tokens() -> None:
    assert run.compute_cost((2.0, 10.0), 1000, 100) == pytest.approx((1000 * 2 + 100 * 10) / 1e6)
    # 900 of the 1000 input tokens are audio, at 40 $/M
    assert run.compute_cost((2.0, 10.0), 1000, 100, 900, 40.0) == pytest.approx((100 * 2 + 900 * 40 + 100 * 10) / 1e6)
    # no audio price: the input price
    assert run.compute_cost((2.0, 10.0), 1000, 100, 900, None) == run.compute_cost((2.0, 10.0), 1000, 100)


@pytest.fixture
def pricing(tmp_path):
    path = tmp_path / "pricing.yaml"
    path.write_text(
        "- id: google/gemini-x\n  price: [0.5, 3.0]\n  flex: 0.5\n  audio_price: 1.0\n  audio_tokens_per_second: 25\n"
        "- id: openai/gpt-audio\n  price: [2.5, 10.0]\n"
        "- id: claude-x\n  price: [3.0, 15.0]\n",
        encoding="utf-8",
    )
    return run.load_pricing(path)


def test_audio_pricing(pricing) -> None:
    assert pricing.issues == []
    assert pricing.audio_price("google/gemini-x", "openrouter") == 1.0
    assert pricing.audio_price("google/gemini-x", "openrouter", flex=True) == 0.5
    assert pricing.audio_tokens_per_second("google/gemini-x", "openrouter") == 25
    assert pricing.audio_price("openai/gpt-audio", "openrouter") is None  # input price
    assert pricing.audio_tokens_per_second("openai/gpt-audio", "openrouter") == run.DEFAULT_AUDIO_TOKENS_PER_SECOND


def test_invalid_audio_pricing(tmp_path: Path) -> None:
    path = tmp_path / "bad_pricing.yaml"
    path.write_text("- id: bad/one\n  price: [1, 1]\n  audio_price: -1\n  audio_tokens_per_second: 0\n",
                    encoding="utf-8")
    messages = [i.message for i in run.load_pricing(path).issues]
    assert any("audio_price must be a number >= 0" in m for m in messages)
    assert any("audio_tokens_per_second must be a positive number" in m for m in messages)


# ── planning, cache key, validation ───────────────────────────────────────────


def campaign(tmp_path: Path, **transcription_step) -> dict:
    prompt = tmp_path / "transcription_V1.md"
    prompt.write_text(PROMPT, encoding="utf-8")
    correction_prompt = tmp_path / "correction_V1.md"
    correction_prompt.write_text("Corrige.", encoding="utf-8")
    return {
        "dataset_version": "t1",
        "defaults": {"input_source": "gold"},  # campaign default: not used by the audio step
        "models": {
            "gemini": {"id": "google/gemini-x", "provider": "openrouter", "params": {"temperature": 0}},
            "claude": {"id": "claude-x", "provider": "anthropic"},
        },
        "steps": {
            "transcription": {"prompts": [str(prompt)], "models": ["gemini"], "repeats": 2, **transcription_step},
            "correction": {"prompts": [str(correction_prompt)], "models": ["gemini"], "input_source": "raw"},
        },
        "budget": {"max_usd": 5},
    }


def plain_item(tmp_path: Path, audio_end: float = 600.0) -> LessonItem:
    folder = tmp_path / "Lesson-MMO"
    folder.mkdir(exist_ok=True)
    (folder / "audio.mp3").write_bytes(b"fake mp3 content")
    segments = [Segment(0, 4, "Alors on commence", 1), Segment(4, 9, "le verset dit", 2)]
    return LessonItem(id="Lesson-MMO", kind="extracts", path=folder, initial=segments, corrected=segments,
                      audio_path=folder / "audio.mp3", audio_end=audio_end)


@pytest.fixture
def use_pricing(monkeypatch, pricing):
    monkeypatch.setattr(run, "load_pricing", lambda *a, **k: pricing)
    return pricing


def test_audio_jobs_use_the_audio_identity_as_input(tmp_path: Path, use_pricing) -> None:
    item = plain_item(tmp_path)
    jobs, skipped = run.Planner(campaign(tmp_path), [item], None).plan(["transcription", "correction"], None, None)
    audio_jobs = [j for j in jobs if j.task == "transcription"]
    assert skipped == [] and len(audio_jobs) == 2  # 2 repeats

    job = audio_jobs[0]
    assert job.input_source == "raw" and job.input_text == ""  # no text input for the metrics
    assert job.input_key == f"audio:{audio.file_sha256(item.audio_path)}:600.00"
    assert job.input_sha == job.input_key
    assert audio_jobs[0].cache_key != audio_jobs[1].cache_key  # repeat index
    # Estimate: 600 s x 25 audio tokens/s, at the audio price
    assert job.est_audio_tokens == 15000
    assert job.est_cost == pytest.approx(run.compute_cost(
        (0.5, 3.0), job.est_tokens_in + 15000, job.est_tokens_out, 15000, 1.0))

    # Text steps keep their cache key formula (no regeneration of cached outputs)
    text_job = next(j for j in jobs if j.task == "correction")
    assert text_job.input_key is None and text_job.input_sha == run.sha256(text_job.input_text)


def test_audio_cache_key_follows_content_and_span(tmp_path: Path, use_pricing) -> None:
    config = campaign(tmp_path)
    item = plain_item(tmp_path)

    def key() -> str:
        jobs, _ = run.Planner(config, [item], None).plan(["transcription"], None, None)
        return jobs[0].cache_key

    base = key()
    assert key() == base
    item.audio_end = 300.0
    assert key() != base
    item.audio_end = 600.0
    item.audio_path.write_bytes(b"another recording")
    assert key() != base


def test_lessons_without_audio_are_skipped(tmp_path: Path, use_pricing) -> None:
    item = plain_item(tmp_path)
    item.audio_path = None
    jobs, skipped = run.Planner(campaign(tmp_path), [item], None).plan(["transcription"], None, None)
    assert jobs == [] and skipped == ["transcription | Lesson-MMO: no audio file"]


def test_pipeline_edition_from_transcription(tmp_path: Path, use_pricing) -> None:
    config = campaign(tmp_path)
    edition_prompt = tmp_path / "edition_V1.md"
    edition_prompt.write_text("Rédige.", encoding="utf-8")
    config["steps"]["edition"] = {"prompts": [str(edition_prompt)], "models": ["gemini"],
                                  "input_source": "pipeline", "from_step": "transcription"}
    assert errors_of(config, [plain_item(tmp_path)]) == []

    class FakeDB:
        def __init__(self):
            self.keys = []

        def cached(self, key):
            self.keys.append(key)
            return {"id": 7, "output": "- [0s - 52s] Bonjour"}

    db = FakeDB()
    planner = run.Planner(config, [plain_item(tmp_path)], db)
    jobs, _ = planner.plan(["edition"], None, None)
    transcription_job = planner.make_job("transcription", jobs[0].item, "gemini", config["steps"]["transcription"]["prompts"][0], 0)
    planner.resolve_input(transcription_job)
    assert jobs[0].input_text == "- [0s - 52s] Bonjour" and jobs[0].input_generation_id == 7
    assert transcription_job.cache_key in db.keys


def errors_of(config: dict, items: list[LessonItem]) -> list[str]:
    return [i.message for i in run.validate_config(config, items) if i.level == "error"]


def test_valid_transcription_campaign(tmp_path: Path, use_pricing) -> None:
    assert errors_of(campaign(tmp_path), [plain_item(tmp_path)]) == []


def test_audio_step_input_source_must_be_raw(tmp_path: Path, use_pricing) -> None:
    errors = errors_of(campaign(tmp_path, input_source="gold"), [plain_item(tmp_path)])
    assert any("input_source must be 'raw'" in e for e in errors)


def test_audio_step_rejects_providers_without_audio(tmp_path: Path, use_pricing) -> None:
    config = campaign(tmp_path, models=["gemini", "claude"])
    assert any("'claude': provider 'anthropic' does not accept audio" in e
               for e in errors_of(config, [plain_item(tmp_path)]))


def test_correction_cannot_follow_a_transcription(tmp_path: Path, use_pricing) -> None:
    config = campaign(tmp_path)
    config["steps"]["correction"].update(input_source="pipeline", from_step="transcription")
    assert any("not corrected (skip_correction)" in e for e in errors_of(config, [plain_item(tmp_path)]))


def test_missing_ffmpeg_is_a_config_error(tmp_path: Path, use_pricing, monkeypatch) -> None:
    def no_ffmpeg() -> str:
        raise audio.AudioError("ffmpeg is required")

    monkeypatch.setattr(run, "ffmpeg", no_ffmpeg)
    assert any("audio steps need ffmpeg" in e for e in errors_of(campaign(tmp_path), [plain_item(tmp_path)]))


# ── execution cost ────────────────────────────────────────────────────────────


def job_with(tmp_path: Path, use_pricing, func) -> run.Job:
    jobs, _ = run.Planner(campaign(tmp_path), [plain_item(tmp_path)], None).plan(["transcription"], None, None)
    job = jobs[0]
    job.func, job.max_retries = func, 1
    return job


def test_execute_prices_audio_tokens(tmp_path: Path, use_pricing) -> None:
    def adapter(text, **_kwargs):
        return {"output": "x", "tokens_in": 1000, "tokens_out": 100, "audio_tokens_in": 900, "cost_usd": None}

    outcome = run.execute(job_with(tmp_path, use_pricing, adapter))
    assert outcome.cost_usd == pytest.approx((100 * 0.5 + 900 * 1.0 + 100 * 3.0) / 1e6)


def test_execute_adds_failed_attempts_to_the_reported_cost(tmp_path: Path, use_pricing, monkeypatch) -> None:
    monkeypatch.setattr(run, "RETRY_DELAY_S", 0)
    calls = []

    def adapter(text, **_kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise StepError("502", tokens_in=1000, tokens_out=0, audio_tokens_in=900)
        return {"output": "x", "tokens_in": 1000, "tokens_out": 100, "audio_tokens_in": 900, "cost_usd": 0.01}

    outcome = run.execute(job_with(tmp_path, use_pricing, adapter))
    assert outcome.attempts == 2 and outcome.error is None
    assert outcome.cost_usd == pytest.approx(0.01 + (100 * 0.5 + 900 * 1.0) / 1e6)


# ── speaker voice samples ─────────────────────────────────────────────────────

RAV = ("Rav", b"rav-sample", "mp3", 2.5)
ELEVE = ("Élève", b"eleve-sample", "mp3", 3.0)
SANS = ("Sans échantillon", None, None, 0.0)


def test_default_speaker_is_the_first_of_the_app(tmp_path: Path, no_app_speakers) -> None:
    no_app_speakers.value = (RAV, ELEVE)
    item = plain_item(tmp_path)
    assert steps.lesson_speakers(item, {}) == ["Rav"]
    assert steps.lesson_speakers(item, {"speakers": "none"}) == []
    assert steps.lesson_speakers(item, {"speakers": ["Élève", "Rav"]}) == ["Rav", "Élève"]  # display order
    item.meta = {"speaker": "Élève"}
    assert steps.lesson_speakers(item, {}) == ["Élève"]  # the lesson's speaker
    item.meta = {"speaker": ["Élève", "Rav"]}
    assert steps.lesson_speakers(item, {}) == ["Rav", "Élève"]
    assert steps.lesson_speakers(item, {"speakers": ["Rav"]}) == ["Rav"]  # the step param wins
    with pytest.raises(steps.StepError, match="unknown speakers"):
        steps.lesson_speakers(item, {"speakers": ["Personne"]})
    with pytest.raises(steps.StepError, match="'speakers' must be"):
        steps.lesson_speakers(item, {"speakers": "all"})


def test_speakers_without_sample_are_not_sent(tmp_path: Path, no_app_speakers) -> None:
    no_app_speakers.value = (SANS, RAV)
    item = plain_item(tmp_path)
    assert steps.speaker_references(item, {}) == []  # the default speaker has no sample
    assert steps.speakers_input_key(item, {}) is None
    assert [r.name for r in steps.speaker_references(item, {"speakers": ["Rav", "Sans échantillon"]})] == ["Rav"]


def test_voice_samples_enter_the_cache_key_and_the_estimate(tmp_path: Path, use_pricing, no_app_speakers) -> None:
    config = campaign(tmp_path)
    item = plain_item(tmp_path)

    def job():
        jobs, _ = run.Planner(config, [item], None).plan(["transcription"], None, None)
        return jobs[0]

    without = job()
    no_app_speakers.value = (RAV,)
    with_rav = job()
    assert with_rav.input_key.startswith(without.input_key + "|speakers:")
    assert with_rav.cache_key != without.cache_key
    # 600 s of lesson + the 2.5 s sample with each of the 10 chunks of 60 s, x 25 audio tokens/s
    assert with_rav.est_audio_tokens == (600 + 25) * 25
    no_app_speakers.value = (("Rav", b"another sample", "mp3", 2.5),)
    assert job().cache_key != with_rav.cache_key
    config["steps"]["transcription"].setdefault("params", {})["speakers"] = "none"
    assert job().input_key == without.input_key


@needs_ffmpeg
def test_voice_samples_are_sent_with_every_chunk(tmp_path: Path, fake_llm, no_app_speakers) -> None:
    import base64

    no_app_speakers.value = (RAV,)
    llm = fake_llm()
    result = transcribe(audio_item(tmp_path))
    assert result["meta"]["speaker_references"] == ["Rav"]
    for messages in llm.messages:
        blocks = messages[0].content
        assert "Référence vocale (locuteur principal) : Rav" in blocks[0]["text"]
        assert base64.b64decode(blocks[1]["input_audio"]["data"]) == b"rav-sample"


def test_meta_speakers_are_checked(tmp_path: Path, use_pricing, no_app_speakers) -> None:
    no_app_speakers.value = (RAV,)
    item = plain_item(tmp_path)
    item.meta = {"speaker": "Inconnu"}
    issues = run.validate_config(campaign(tmp_path), [item])
    assert any("meta.yaml speaker 'Inconnu' not in the app DB" in i.message for i in issues)
