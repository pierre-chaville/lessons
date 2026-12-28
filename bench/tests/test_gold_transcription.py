"""gold.py transcription step: audio.<ext> -> corrected.md (no LLM call, no ffmpeg)."""

from dataclasses import replace

import pytest
import yaml

from bench import gold
from bench.dataset import LessonItem, parse_transcript
from bench.run import Pricing

PROMPT = "Transcris l'audio."


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    monkeypatch.setattr(gold, "audio_duration", lambda path: 600.0)
    (tmp_path / "prompt.md").write_text(PROMPT, encoding="utf-8")
    folder = tmp_path / "Lesson"
    folder.mkdir()
    (folder / "meta.yaml").write_text("lesson: Test\nlesson_id: abc\n", encoding="utf-8")
    (folder / "audio.mp3").write_bytes(b"fake")
    return folder


def spec(tmp_path, provider="openrouter"):
    return {"prompt": str(tmp_path / "prompt.md"),
            "model": {"id": "qwen/omni", "provider": provider, "params": {"temperature": 1.0}}}


def transcription_step(func=None):
    step = gold.GOLD_STEPS[0]
    assert step.name == "transcription" and step.audio and step.target == "corrected.md"
    return replace(step, func=func) if func else step


def pricing():
    p = Pricing(path=None, prices={("qwen/omni", None): (1.0, 2.0)}, issues=[])
    p.audio_prices[("qwen/omni", None)] = 10.0
    p.audio_rates[("qwen/omni", None)] = 10.0
    return p


def item(folder):
    return LessonItem(id=folder.name, kind="extracts", path=folder)


def test_plan_whole_file_and_cost(lesson, tmp_path):
    task, = gold.plan([item(lesson)], [transcription_step()], {"transcription": spec(tmp_path)}, pricing())
    assert task.status == gold.RUN
    assert task.item.audio_path == lesson / "audio.mp3" and task.item.audio_end == 600.0
    assert task.est_audio_tokens == 6000
    assert task.est_tokens_in > task.est_audio_tokens
    text_in = task.est_tokens_in - 6000
    assert task.est_cost == pytest.approx((text_in * 1.0 + 6000 * 10.0 + task.est_tokens_out * 2.0) / 1e6)
    assert "whole file" in gold.audio_span_text(task.item)


def test_plan_audio_end_from_meta(lesson, tmp_path):
    (lesson / "meta.yaml").write_text("lesson: Test\naudio_end: 420\n", encoding="utf-8")
    task, = gold.plan([item(lesson)], [transcription_step()], {"transcription": spec(tmp_path)}, pricing())
    assert task.item.audio_end == 420.0
    assert "(audio_end)" in gold.audio_span_text(task.item)


@pytest.mark.parametrize("setup, status, problem", [
    (lambda f: (f / "audio.mp3").unlink(), gold.NO_INPUT, "no audio file"),
    (lambda f: (f / "audio.wav").write_bytes(b"x"), gold.NO_INPUT, "several audio files"),
    (lambda f: (f / "meta.yaml").write_text("a: 1\nb\n", encoding="utf-8"), gold.NO_INPUT, "not valid YAML"),
    (lambda f: (f / "corrected.md").write_text("- [0s - 1s] x\n", encoding="utf-8"), gold.EXISTS, None),
])
def test_plan_statuses(lesson, tmp_path, setup, status, problem):
    setup(lesson)
    task, = gold.plan([item(lesson)], [transcription_step()], {"transcription": spec(tmp_path)}, pricing())
    assert task.status == status
    assert (problem in task.problem) if problem else task.problem is None


def test_edition_chained_after_transcription(lesson, tmp_path):
    edition = next(s for s in gold.GOLD_STEPS if s.name == "edition")
    specs = {"transcription": spec(tmp_path), "edition": spec(tmp_path)}
    tasks = gold.plan([item(lesson)], [transcription_step(), edition], specs, pricing())
    assert [(t.status, t.chained) for t in tasks] == [(gold.RUN, False), (gold.RUN, True)]


def test_check_config_rejects_non_audio_provider(lesson, tmp_path):
    problems = gold.check_config({"transcription": spec(tmp_path, provider="anthropic")}, [transcription_step()])
    assert len(problems) == 1 and "does not accept audio input" in problems[0]


def test_transcription_and_correction_are_exclusive(lesson, tmp_path, capsys):
    config = tmp_path / "gold.yaml"
    config.write_text(yaml.safe_dump({
        "dataset": {"extracts": [str(lesson)]},
        "steps": {"transcription": spec(tmp_path), "correction": spec(tmp_path)},
    }), encoding="utf-8")
    assert gold.main(["--config", str(config), "--dry-run"]) == 2
    assert "both write corrected.md" in capsys.readouterr().out
    assert gold.main(["--config", str(config), "--dry-run", "--steps", "transcription"]) == 0


def test_run_writes_corrected(lesson, tmp_path, capsys):
    calls = []

    def fake(text, *, item, provider, model, prompt, params, timeout):
        calls.append((text, item.audio_end, provider, model, prompt, params))
        return {"output": "- [0s - 60s] Bonjour\n- [60s - 118s] la suite\n", "tokens_in": 1000,
                "tokens_out": 100, "audio_tokens_in": 600, "cost_usd": None,
                "meta": {"segments": 2, "chunks": 3, "chunks_without_speech": 1, "chunk_retries": 1,
                         "new_glossary_entries": ["תורה"]}}

    step = transcription_step(fake)
    specs = {"transcription": spec(tmp_path)}
    tasks = gold.plan([item(lesson)], [step], specs, pricing())
    assert gold.run(tasks, specs, pricing(), timeout=10, retries=0) == 0

    assert calls == [("", 600.0, "openrouter", "qwen/omni", PROMPT, {"temperature": 1.0})]
    segments, problems = parse_transcript((lesson / "corrected.md").read_text(encoding="utf-8"))
    assert [s.text for s in segments] == ["Bonjour", "la suite"] and not problems
    out = capsys.readouterr().out
    assert "audio.mp3 -> corrected.md" in out
    assert f"${(400 * 1.0 + 600 * 10.0 + 100 * 2.0) / 1e6:.4f}" in out
    assert "2 segment(s) from 3 chunk(s), 1 without speech, 1 chunk call(s) retried" in out
    assert "glossary: 1 new entry" in out


def test_sanity_warning_on_unparsed_lines():
    warnings = gold.sanity_warnings(transcription_step(), "", "- [0s - 60s] ok\nnot a segment\n")
    assert warnings and "1 line(s)" in warnings[0]


def test_step_timeouts():
    correction = next(s for s in gold.GOLD_STEPS if s.name == "correction")
    assert gold.step_timeout(transcription_step(), None) == 180
    assert gold.step_timeout(correction, None) == gold.DEFAULT_TIMEOUT_S == 600
    assert gold.step_timeout(transcription_step(), 60) == gold.step_timeout(correction, 60) == 60
