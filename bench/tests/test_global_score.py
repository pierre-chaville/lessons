"""Global score of a step (bench/global_score.py) and its validation by --check."""

import pytest

from bench import global_score
from bench.review_app.metrics_table import columns as metric_columns
from bench.run import _global_score_issues

STEP = {"task": "transcription", "metrics": ["correction_judge", "hebrew_identification", "wer_french",
                                             "chunk_integrity", "hebrew_script_rate", "audience_detection"]}
DEFINITION = {
    "version": 1,
    "components": {
        "correction_judge_impact": {"weight": 0.40, "metric": "correction_judge", "scale": {"best": 0, "worst": 50}},
        "hebrew_identification": {"weight": 0.20},
        "wer_french": {"weight": 0.15},
        "lost_words": {"weight": 0.15},
        "audience_detection": {"weight": 0.10},
    },
    "gates": {
        "chunk_failing": {"metric": "chunk_integrity.failing", "max": 0},
        "hebrew_script_rate": {"min": 0.98},
    },
}


def _values(columns, **by_label):
    """One value per step column, from `metric` or `metric__detail` keyword names."""
    values = []
    for name, _, column in columns:
        key = name if column.label == name else f"{name}__{column.label}"
        values.append(by_label.get(key))
    return values


def test_weighted_mean_of_normalized_components():
    columns = metric_columns(STEP)
    score = global_score.parse(DEFINITION, columns)
    assert score.title == "global_score v1"
    values = _values(columns, correction_judge=10.0, hebrew_identification=0.9, wer_french=0.1,
                     chunk_integrity__lost_words=0.05, audience_detection=0.8,
                     chunk_integrity__failing=0, hebrew_script_rate=0.99)
    result = score.compute(values)
    expected = 0.40 * 0.8 + 0.20 * 0.9 + 0.15 * 0.9 + 0.15 * 0.95 + 0.10 * 0.8
    assert result["value"] == pytest.approx(expected)
    assert result == {"value": pytest.approx(expected), "missing": [], "gates_failed": []}


def test_clipping_missing_components_and_gates():
    columns = metric_columns(STEP)
    score = global_score.parse(DEFINITION, columns)
    values = _values(columns, correction_judge=80.0, hebrew_identification=1.0, wer_french=0.0,
                     chunk_integrity__lost_words=0.0, chunk_integrity__failing=2, hebrew_script_rate=0.9)
    result = score.compute(values)
    # judge beyond the worst bound -> 0; audience undefined -> left out, the others re-weighted
    assert result["value"] == pytest.approx((0.20 + 0.15 + 0.15) / 0.90)
    assert result["missing"] == ["audience_detection"]
    assert result["gates_failed"] == ["chunk_failing <= 0", "hebrew_script_rate >= 0.98"]
    assert score.compute([None] * len(columns)) == {"value": None, "missing": list(DEFINITION["components"]),
                                                    "gates_failed": []}


@pytest.mark.parametrize("definition, problem", [
    ({"components": {"correction_judge": {"weight": 1}}}, "needs a scale"),
    ({"components": {"nope": {"weight": 1}}}, "unknown column 'nope'"),
    ({"components": {"wer_french": {"weight": 0}}}, "weight must be a number > 0"),
    ({"components": {"wer_french": {"weight": 1, "scale": [0.2, 0.2]}}}, "two different numbers"),
    ({"components": {}}, "non-empty mapping"),
    ({"components": {"wer_french": 1}, "gates": {"failing": {}}}, "needs a number min"),
    ({"components": {"wer_french": 1}, "weights": {}}, "unknown keys: weights"),
])
def test_invalid_definitions(definition, problem):
    with pytest.raises(global_score.GlobalScoreError) as error:
        global_score.parse(definition, metric_columns(STEP))
    assert any(problem in p for p in error.value.problems), error.value.problems


def test_bare_detail_and_explicit_scale():
    columns = metric_columns(STEP)
    score = global_score.parse({"components": {"failing": {"weight": 1, "scale": [0, 4]}}}, columns)
    assert score.compute(_values(columns, chunk_integrity__failing=1))["value"] == pytest.approx(0.75)
    score = global_score.parse({"components": {"wer_french": {"weight": 1, "scale": {"best": 0, "worst": 0.2}}}}, columns)
    assert score.compute(_values(columns, wer_french=0.05))["value"] == pytest.approx(0.75)


def test_step_definition_wins_and_campaign_one_applies_only_where_possible():
    other = {"task": "summary", "metrics": ["length_ratio"]}
    config = {"global_score": DEFINITION, "steps": {"transcription": STEP, "summary": other}}
    assert global_score.for_step(config, "transcription", metric_columns(STEP)) is not None
    assert global_score.for_step(config, "summary", metric_columns(other)) is None
    issues = _global_score_issues(config)
    assert [i.level for i in issues] == ["warning"]  # applied to transcription, not to summary

    config["steps"]["transcription"] = {**STEP, "global_score": {"components": {"nope": 1}}}
    with pytest.raises(global_score.GlobalScoreError):
        global_score.for_step(config, "transcription", metric_columns(STEP))
    levels = [i.level for i in _global_score_issues(config)]
    assert "error" in levels  # invalid step definition, and the campaign one applies nowhere


def test_check_accepts_the_audience_campaign_definition():
    assert _global_score_issues({"global_score": DEFINITION, "steps": {"transcription": STEP}}) == []
