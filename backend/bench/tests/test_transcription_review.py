"""Transcription step, phase 4: review app. Lesson view by audio chunk (counters equal to the
metrics), ASR baseline row, audio endpoint with HTTP Range, gold edition from a transcription step."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from bench.dataset import LessonItem, format_transcript, parse_transcript
from bench.metrics import hebrew, hebrew_identification, wer_french
from bench.metrics.hebrew import Glossary, analyze
from bench.review_app import api, data
from bench.review_app.metrics_table import ASR_BASELINE_LABEL, baseline_row, columns

GOLD = ("- [0s - 10s] Alors on commence la leçon de ce soir\n"
        "- [10s - 20s] sur la fête de פֶּסַח et la sortie d'Égypte\n"
        "- [20s - 30s] le verset dit que la תּוֹרָה est donnée\n"
        "- [30s - 40s] au mont Sinaï devant tout le peuple réuni\n")
ASR = ("- [0s - 10s] alors on commence la leçon de ce soir\n"
       "- [10s - 20s] sur la fête de Pessah et la sortie d'Égypte\n"
       "- [20s - 30s] le verset dit que la Torah est donnée\n"
       "- [30s - 40s] au mont Sinaï devant tout le peuple réuni\n")
FULL = ("- [0s - 25s] Alors on commence la leçon de ce soir sur la fête de Pessah et la sortie d'Égypte\n"
        "- [25s - 40s] le verset dit que la מִצְוָה est donnée au mont Sinaï devant tout le peuple réuni\n")
SKIPPED = "- [0s - 25s] Alors on commence la leçon de ce soir sur la fête de פֶּסַח et la sortie d'Égypte\n"
STEP = {"task": "transcription", "metrics": ["hebrew_identification", "wer_french"]}


@pytest.fixture(autouse=True)
def no_app_glossary(monkeypatch):
    monkeypatch.setattr(hebrew, "_app_glossary_index", lambda: Glossary(()))
    analyze.cache_clear()
    yield
    analyze.cache_clear()


def item(path: Path | None = None) -> LessonItem:
    return LessonItem("Lesson-MMO", "extracts", path, initial=parse_transcript(ASR)[0],
                      corrected=parse_transcript(GOLD)[0])


# ── lesson view by audio chunk ────────────────────────────────────────────────


def test_one_row_per_audio_chunk_matched_across_models():
    view = data._transcription_rows(item(), {"full": FULL, "skipped": SKIPPED}, STEP)
    assert view["segment_view"] == "hebrew" and view["row_unit"] == "chunk"
    rows = view["segments"]
    assert [(r["start"], r["end"], r["chunk"], [g["start"] for g in r["gold_segments"]]) for r in rows] == [
        (0, 25, True, [0, 10]),
        (25, 40, True, [20, 30]),  # "skipped" has no chunk there: same gold segments, same row
    ]
    second = rows[1]
    assert second["cells"]["skipped"]["no_text"] and second["cells"]["skipped"]["worst"] == "error"
    assert "no_text" not in second["cells"]["full"]
    # ASR column: the initial.md segments starting in the span; gold segments editable one by one
    assert second["initial"]["text"] == "le verset dit que la Torah est donnée au mont Sinaï devant tout le peuple réuni"
    assert second["gold_segments"][0] == {**second["gold_segments"][0], "start": 20, "end": 30,
                                          "raw": "le verset dit que la תּוֹרָה est donnée",
                                          "initial": "le verset dit que la Torah est donnée"}


@pytest.mark.parametrize("output", [FULL, SKIPPED])
def test_counters_equal_the_metric_details(output):
    options = {"align": "time", "latin_weight": 0.5}
    view = data._transcription_rows(item(), {"m": output}, STEP)
    totals = view["segment_totals"]["models"]["m"]
    identification = hebrew_identification.compute(output, reference=GOLD, options=options).details
    french = wer_french.compute(output, reference=GOLD, options={"align": "time"}).details
    for category in ("wrong_word", "missing", "latin_correct", "spelling_variant"):
        assert totals.get(category, 0) == identification[category], category
    assert totals.get("french_error", 0) == french["french_errors"]


def test_judge_verdicts_are_found_by_chunk_label():
    judgment = {"verdicts": [{"id": 1, "segment": "25s - 40s", "category": "wrong_word", "gold": "תּוֹרָה",
                              "output": "מִצְוָה", "severity": 3, "recoverable_from_context": False,
                              "who_is_right": "gold", "explanation": "x", "model_error": True}]}
    view = data._transcription_rows(item(), {"full": FULL}, {**STEP, "metrics": ["correction_judge"]},
                                    {"full": judgment})
    assert view["judge"]["totals"]["full"]["critical"] == 1
    assert view["segments"][1]["cells"]["full"]["judge_worst"] == "critical"


# ── ASR baseline row ──────────────────────────────────────────────────────────


def test_asr_baseline_row_scores_initial_md():
    job = SimpleNamespace(task="transcription", item=item(), input_text="")
    step_columns = columns(STEP)
    label, cells = baseline_row([job], step_columns)
    assert label == ASR_BASELINE_LABEL
    # The ASR writes פֶּסַח and תּוֹרָה in Latin script: right words, half credit each
    assert cells[0][0] == pytest.approx(0.5)
    no_asr = SimpleNamespace(task="transcription", item=LessonItem("x", "extracts", None,
                                                                   corrected=parse_transcript(GOLD)[0]), input_text="")
    assert baseline_row([no_asr], step_columns)[1][0] == (None, None)


# ── audio endpoint ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("header, size, expected", [
    (None, 100, None), ("bytes=0-9", 100, (0, 9)), ("bytes=90-", 100, (90, 99)), ("bytes=-10", 100, (90, 99)),
    ("bytes=95-200", 100, (95, 99)),
])
def test_byte_range(header, size, expected):
    assert api.byte_range(header, size) == expected


@pytest.mark.parametrize("header", ["bytes=100-", "bytes=5-2", "bytes=-", "items=0-1", "bytes=0-1,4-5"])
def test_unsatisfiable_ranges(header):
    with pytest.raises(ValueError):
        api.byte_range(header, 100)


def test_audio_endpoint_serves_ranges(tmp_path: Path, monkeypatch):
    audio = tmp_path / "cut.mp3"
    audio.write_bytes(bytes(range(256)) * 4)
    monkeypatch.setattr(data, "lesson_audio", lambda stem, step, lesson: audio)
    client = TestClient(api.app)
    url = "/api/campaigns/c/steps/transcription/lessons/Lesson-MMO/audio"
    whole = client.get(url)
    assert whole.status_code == 200 and whole.headers["accept-ranges"] == "bytes"
    assert whole.headers["content-type"] == "audio/mpeg" and len(whole.content) == 1024
    part = client.get(url, headers={"Range": "bytes=256-259"})
    assert part.status_code == 206 and part.content == bytes([0, 1, 2, 3])
    assert part.headers["content-range"] == "bytes 256-259/1024"
    outside = client.get(url, headers={"Range": "bytes=5000-"})
    assert outside.status_code == 416 and outside.headers["content-range"] == "bytes */1024"


def test_audio_endpoint_404_without_audio(monkeypatch):
    job = SimpleNamespace(item=LessonItem("Lesson-MMO", "extracts", None), task="transcription")
    campaign = SimpleNamespace(step_jobs=lambda name: [job])
    monkeypatch.setattr(data, "load_campaign", lambda stem: campaign)
    response = TestClient(api.app).get("/api/campaigns/c/steps/transcription/lessons/Lesson-MMO/audio")
    assert response.status_code == 404 and "no audio file" in response.json()["detail"]


# ── gold edition from a transcription step ────────────────────────────────────


def test_gold_segment_can_be_edited_from_a_transcription_step(tmp_path: Path, monkeypatch):
    (tmp_path / "corrected.md").write_text(GOLD, encoding="utf-8")
    job = SimpleNamespace(item=item(tmp_path), task="transcription")
    monkeypatch.setattr(data, "load_campaign", lambda stem: SimpleNamespace(step_jobs=lambda name: [job]))
    monkeypatch.setattr(data, "BENCH_DIR", tmp_path)
    data.update_gold_segment("c", "transcription", "Lesson-MMO", 20, 30, "le verset dit que la תּוֹרָה est donnée",
                             "le verset dit que la תּוֹרָה est donnée ici")
    segments, _ = parse_transcript((tmp_path / "corrected.md").read_text(encoding="utf-8"))
    assert segments[2].text == "le verset dit que la תּוֹרָה est donnée ici"
    assert format_transcript(segments[:2]) == format_transcript(parse_transcript(GOLD)[0][:2])
