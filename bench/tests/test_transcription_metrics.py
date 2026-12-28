"""Transcription step, phase 3: metrics of a multimodal transcription (one segment per audio chunk)
against corrected.md: time units, latin_weight, chunk_integrity, judge by audio chunk, task defaults
and allowed metrics."""

from pathlib import Path

import pytest

from bench import run
from bench.dataset import LessonItem, parse_transcript
from bench.metrics import chunk_integrity, hebrew, hebrew_identification, wer_french
from bench.metrics import correction_judge as cj
from bench.metrics.hebrew import Glossary, analyze
from bench.metrics.text import aligned_units, time_units
from bench.score import TASK_METRICS, metric_specs, reference_text
from bench.tests.test_transcription_step import campaign, errors_of, plain_item, pricing, use_pricing  # noqa: F401

GOLD = ("- [0s - 10s] Alors on commence la leçon de ce soir\n"
        "- [10s - 20s] sur la fête de פֶּסַח et la sortie d'Égypte\n"
        "- [20s - 30s] le verset dit que la תּוֹרָה est donnée\n"
        "- [30s - 40s] au mont Sinaï devant tout le peuple réuni\n"
        "- [40s - 50s] et chacun entend la voix selon sa force\n"
        "- [50s - 60s] voilà ce que disent nos maîtres sur ce point\n")
# Three chunks: [0 - 25] and [25 - 41] transcribed, [41 - 60] answered NONE (no segment).
CHUNK_1 = "Alors on commence la leçon de ce soir sur la fête de פֶּסַח et la sortie d'Égypte"
CHUNK_2 = "le verset dit que la תּוֹרָה est donnée au mont Sinaï devant tout le peuple réuni"


def transcript(*chunks: tuple[int, int, str]) -> str:
    return "".join(f"- [{start}s - {end}s] {text}\n" for start, end, text in chunks)


OUTPUT = transcript((0, 25, CHUNK_1), (25, 41, CHUNK_2))


@pytest.fixture(autouse=True)
def no_app_glossary(monkeypatch):
    monkeypatch.setattr(hebrew, "_app_glossary_index", lambda: Glossary(()))
    analyze.cache_clear()
    yield
    analyze.cache_clear()


# ── time units ────────────────────────────────────────────────────────────────


def test_gold_segments_go_to_the_chunk_holding_their_middle():
    units = time_units(GOLD, OUTPUT)
    assert [(u.start, u.end, u.gold_indices) for u in units] == [
        (0, 25, (0, 1)),
        (25, 41, (2, 3)),  # [20 - 30]: middle 25 is in the second chunk
        (40, 60, (4, 5)),  # outside every chunk (NONE): its own unit, empty output
    ]
    assert units[0].texts == ("Alors on commence la leçon de ce soir sur la fête de פֶּסַח et la sortie d'Égypte",
                              CHUNK_1)
    assert units[2].texts[1] == ""


def test_gaps_are_grouped_by_run_and_kept_in_time_order():
    output = transcript((10, 30, "x"), (50, 60, "y"))  # nothing before 10 s nor between 30 and 50 s
    assert [(u.start, u.end, u.gold_indices, u.texts[1]) for u in time_units(GOLD, output)] == [
        (0, 10, (0,), ""), (10, 30, (1, 2), "x"), (30, 50, (3, 4), ""), (50, 60, (5,), "y")]


def test_aligned_units_prefers_segments_then_time_then_whole_text():
    assert aligned_units(GOLD, GOLD, "time")[1] == "segment"
    units, alignment = aligned_units(GOLD, OUTPUT, "segment")
    assert alignment is None and len(units) == 1  # whole text, as before for the correction
    assert aligned_units(GOLD, OUTPUT, "time")[1] == "time"
    assert aligned_units(GOLD, "plain text, no segments", "time")[1] is None
    segment_units, _ = aligned_units(GOLD, GOLD)
    assert (segment_units[1].start, segment_units[1].end, segment_units[1].gold_indices) == (10, 20, (1,))


def test_hebrew_metrics_on_time_units():
    result = wer_french.compute(OUTPUT, reference=GOLD, options={"align": "time"})
    assert result.details["alignment"] == "time"
    assert result.details["deletions"] == 17  # the NONE chunk: its 17 gold words are missing
    assert result.details["substitutions"] == result.details["insertions"] == 0
    identification = hebrew_identification.compute(OUTPUT, reference=GOLD, options={"align": "time"})
    assert identification.value == 1.0 and identification.details["alignment"] == "time"


# ── latin_weight ──────────────────────────────────────────────────────────────


def test_latin_weight_makes_a_transliteration_half_an_error():
    output = OUTPUT.replace("פֶּסַח", "Pessah")
    full = hebrew_identification.compute(output, reference=GOLD, options={"align": "time"})
    half = hebrew_identification.compute(output, reference=GOLD, options={"align": "time", "latin_weight": 0.5})
    assert full.details["latin_correct"] == 1 and full.details["exact"] == 1
    assert full.value == 1.0  # correction default: a right transliteration is right
    assert half.value == pytest.approx(0.75) and half.details["latin_weight"] == 0.5
    assert half.details["identified"] == 2  # the counts do not change


@pytest.mark.parametrize("weight", [-0.1, 1.5, "half", True])
def test_latin_weight_is_checked(weight):
    assert hebrew_identification.check_options({"latin_weight": weight})
    assert hebrew_identification.check_options({"latin_weight": 0.5}) == []
    assert hebrew_identification.check_options({"align": "audio"})


# ── chunk_integrity ───────────────────────────────────────────────────────────


def failing(result) -> list[tuple[str, list[str]]]:
    return [(u["time"], u["causes"]) for u in result.details["failing_units"]]


def test_chunk_integrity_flags_a_skipped_and_a_translated_chunk():
    translated = transcript((0, 25, CHUNK_1),
                            (25, 41, "the verse says that the Torah is given at mount Sinai before all the people"))
    result = chunk_integrity.compute(translated, reference=GOLD)
    assert failing(result) == [("25s - 41s", ["lost", "extra"]), ("40s - 1m 00s", ["no_output"])]
    assert result.value == pytest.approx(1 / 3)
    assert result.details["counted"] == 3 and result.details["no_output"] == 1
    assert result.details["alignment"] == "time"


def test_chunk_integrity_passes_a_faithful_transcription():
    whole = transcript((0, 25, CHUNK_1), (25, 41, CHUNK_2), (41, 60, "et chacun entend la voix selon sa force "
                                                                       "voilà ce que disent nos maîtres sur ce point"))
    result = chunk_integrity.compute(whole, reference=GOLD)
    assert result.value == 1.0 and result.details["lost_words"] == 0 and result.details["extra_words"] == 0


def test_chunk_integrity_detects_a_repetition_loop():
    looping = transcript((0, 25, CHUNK_1 + " et la sortie et la sortie et la sortie et la sortie"),
                         (25, 41, CHUNK_2))
    result = chunk_integrity.compute(looping, reference=GOLD, options={"max_extra": 0.9})
    assert failing(result)[0] == ("0s - 25s", ["loop"])
    assert result.details["failing_units"][0]["loop"] == "et la sortie ×4"


def test_chunk_integrity_ignores_repetitions_of_the_gold():
    gold = "- [0s - 10s] " + "non non non non non non non non non non non non non" + "\n"
    output = transcript((0, 10, "non non non non non non non non non non non non non"))
    assert chunk_integrity.compute(output, reference=gold).value == 1.0


def test_chunk_integrity_options():
    assert chunk_integrity.check_options({}) == []
    assert chunk_integrity.check_options({"max_lost": 2})
    assert chunk_integrity.check_options({"loop_repeats": 1})
    assert chunk_integrity.check_options({"align": "chunk"})


# ── correction_judge by audio chunk ───────────────────────────────────────────

WRONG = transcript((0, 25, CHUNK_1), (25, 41, CHUNK_2.replace("תּוֹרָה", "מִצְוָה")))
ASR = ("- [15s - 29s] le verset dit que la Torah est donnée\n"
       "- [30s - 39s] au mont Sinaï devant tout le peuple\n")
TRANSCRIPTION_OPTIONS = {"align": "time", "task": "transcription"}


def item(initial: str = ASR) -> LessonItem:
    return LessonItem("x", "extracts", None, initial=parse_transcript(initial)[0], corrected=parse_transcript(GOLD)[0])


def test_judge_groups_the_discrepancies_by_audio_chunk():
    _, found = cj.discrepancies(WRONG, GOLD, "", TRANSCRIPTION_OPTIONS)
    assert [(d.category, d.gold, d.output, d.segment) for d in found] == [
        ("wrong_word", "תּוֹרָה", "מִצְוָה", "25s - 41s"),
        ("french_error", "et chacun entend la voix selon sa force voilà ce que disent nos maîtres sur ce point",
         "", "40s - 1m 00s"),
    ]
    text = cj._segments_text(found, GOLD, WRONG, "", 1, align="time")
    assert "### Audio chunk [25s - 41s]" in text
    assert "previous (gold): sur la fête de פֶּסַח et la sortie d'Égypte" in text
    assert "gold: le verset dit que la תּוֹרָה est donnée au mont Sinaï devant tout le peuple réuni" in text
    assert "next (gold): et chacun entend la voix selon sa force" in text
    assert "output: (nothing: no text for this audio chunk)" in text
    assert "ASR" not in text and "raw transcription" not in text


class FakeJudge:
    def __init__(self):
        self.prompts = []

    def ask(self, schema, prompt):
        self.prompts.append(prompt)
        return schema(verdicts=[{"diff_id": 1, "severity": 3, "recoverable_from_context": False,
                                 "who_is_right": "gold", "explanation": "other concept"}])


def test_judge_prompt_of_a_transcription_with_asr_context():
    fake = FakeJudge()
    result = cj.compute(WRONG, input_text="", item=item(), options={**TRANSCRIPTION_OPTIONS, "asr_context": True},
                        judge=fake)
    prompt = fake.prompts[0]
    assert "made by a\nmultimodal model directly from the audio" in prompt and "grouped by audio chunk" in prompt
    assert "ASR transcription (another speech-to-text system, may be wrong): au mont Sinaï" in prompt
    assert "le verset dit que la Torah" not in prompt  # middle at 22 s: before the chunk [25 - 41]
    assert result.details["missing_verdicts"] == [2] and result.details["critical_errors"] > 0


def test_judge_prompt_and_inputs_of_a_correction_are_unchanged():
    assert cj.prompt_template({}) is cj.PROMPT
    assert "raw speech-to-text transcription was corrected" in cj.PROMPT
    assert cj.judge_inputs(item(), {}) == cj.judge_inputs(item("- [0s - 1s] autre\n"), {})
    assert cj.judge_inputs(item(), {"asr_context": True}) != cj.judge_inputs(item("- [0s - 1s] autre\n"),
                                                                            {"asr_context": True})


def test_judge_estimate_of_a_transcription_counts_chunks():
    not_generated = cj._gold(item())  # the plan estimates from the gold
    tokens_in, tokens_out = cj.estimate_tokens(not_generated, input_text="", item=item(),
                                               options=TRANSCRIPTION_OPTIONS)
    assert tokens_out == 1 * cj.VERDICTS_PER_CHUNK * cj.TOKENS_PER_VERDICT  # 60 s: one chunk
    assert tokens_in > 0
    assert cj.check_options({"task": "dictation"}) and cj.check_options({"asr_context": "yes"})


# ── task defaults and allowed metrics ─────────────────────────────────────────


def test_transcription_defaults_are_merged_under_the_campaign_options():
    step = {"metrics": ["hebrew_identification", {"wer_french": {"case_sensitive": True}}, "chunk_integrity",
                        {"correction_judge": {"asr_context": True}}]}
    assert metric_specs(step, "transcription") == [
        ("hebrew_identification", {"align": "time", "latin_weight": 0.5}),
        ("wer_french", {"align": "time", "case_sensitive": True}),
        ("chunk_integrity", {}),  # align time is its own default
        ("correction_judge", {"align": "time", "task": "transcription", "asr_context": True}),
    ]
    override = {"metrics": [{"hebrew_identification": {"latin_weight": 1}}]}
    assert metric_specs(override, "transcription") == [("hebrew_identification", {"align": "time", "latin_weight": 1})]
    assert metric_specs({**step, "task": "transcription"}) == metric_specs(step, "transcription")  # review app
    assert metric_specs(step, "correction")[0] == ("hebrew_identification", {})  # correction: unchanged


def test_transcription_reference_is_corrected_md():
    gold_item = item()
    assert reference_text("transcription", gold_item) == reference_text("correction", gold_item)


def test_metrics_of_the_transliterated_correction_are_rejected(tmp_path: Path, use_pricing) -> None:  # noqa: F811
    config = campaign(tmp_path, metrics=["wer", "hebrew_identification", "chunk_integrity", "correction_judge"])
    config["judge"] = {"model": "google/gemini-x", "provider": "openrouter"}
    assert errors_of(config, [plain_item(tmp_path)]) == [
        "step 'transcription': metric 'wer' does not apply to task 'transcription' (allowed: "
        + ", ".join(TASK_METRICS["transcription"]) + ")"]


def test_metric_options_are_checked_with_the_task_defaults(tmp_path: Path, use_pricing) -> None:  # noqa: F811
    config = campaign(tmp_path, metrics=[{"hebrew_identification": {"latin_weight": 2}}])
    errors = errors_of(config, [plain_item(tmp_path)])
    assert len(errors) == 1 and "latin_weight" in errors[0]


def test_planned_transcription_jobs_are_scored(tmp_path: Path, use_pricing) -> None:  # noqa: F811
    """score_jobs: the transcription output against corrected.md, options with the task defaults."""
    from bench.score import score_jobs

    item_ = plain_item(tmp_path)
    config = campaign(tmp_path, metrics=["hebrew_identification", "chunk_integrity"])
    jobs, _ = run.Planner(config, [item_], None).plan(["transcription"], None, None)

    class DB:
        scores = []

        def generation(self, _id):
            return {"output": "- [0s - 9s] Alors on commence le verset dit\n"}

        def upsert_score(self, generation_id, metric, options, value, details):
            self.scores.append((metric, options, value))

        def commit(self):
            pass

    db = DB()
    for job in jobs:
        job.cached_id = 1
    summary = score_jobs(config, jobs[:1], db)
    assert summary.errors == {} and summary.no_reference == set()
    assert db.scores == [("hebrew_identification", {"align": "time", "latin_weight": 0.5}, None),  # no Hebrew
                         ("chunk_integrity", {}, 1.0)]
