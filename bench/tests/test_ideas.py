"""Task `ideas`: output format, step adapter, metrics, planning and review app (no LLM call)."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from bench import ideas as bench_ideas
from bench import run, steps
from bench.dataset import load_dataset
from bench.db import BenchDB
from bench.metrics import get_metric_module
from bench.review_app import data
from bench.score import metric_specs
from bench.tests.test_judge_metrics import FakeJudge
from app.schemas.lesson_idea import ExtractedIdea, ExtractedPart, LessonExtraction

LESSON = """# Pourim

La Meguila ne cite pas le Nom de Hashem.

Le jeûne d'Esther rassemble tout le peuple.

Amalek représente le doute."""
TYPES = [
    {"name": "enseignement", "description": "Thèse du cours", "summary_size": "1 à 2 phrases"},
    {"name": "recit", "description": "Rappel du texte", "summary_size": "2 à 4 phrases"},
]
GOLD = [{"id": 1, "text": "Le Nom est absent.", "importance": "high"},
        {"id": 2, "text": "Amalek est le doute.", "importance": "low"}]


def _idea(title: str, idea_type: str, paragraph: str, verbatim: str, summary: str) -> ExtractedIdea:
    return ExtractedIdea(title=title, idea_type=idea_type, part_index=1, summary=summary,
                         paragraph_ids=[paragraph], representative_verbatim=verbatim)


EXTRACTION = LessonExtraction(
    question_centrale="Pourquoi le Nom\nest-il absent ?",
    fil_conducteur="Du caché --> au dévoilé.",
    parts=[ExtractedPart(part_index=1, title="La Meguila")],
    ideas=[
        _idea("Le Nom caché", "enseignement", "P002", "ne cite pas le Nom", "Le Nom de Hashem n'est pas cité."),
        _idea("Le jeûne", "recit", "P002", "rassemble tout le peuple", "Le jeûne d'Esther rassemble le peuple."),
        _idea("Le doute", "inconnu", "P004", "Amalek représente le doute", "Amalek est le doute absolu."),
        _idea("Sans source", "recit", "P099", "x", "Rien."),
    ],
)


@pytest.fixture
def types_file(tmp_path, monkeypatch) -> str:
    import yaml

    path = tmp_path / "types.yaml"
    path.write_text(yaml.safe_dump(TYPES, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(bench_ideas, "BENCH_DIR", tmp_path)
    return "types.yaml"


@pytest.fixture
def output(types_file, monkeypatch) -> str:
    return _generate(types_file, monkeypatch)["output"]


def _generate(types_file: str, monkeypatch, extraction: LessonExtraction = EXTRACTION, prompts: list | None = None) -> dict:
    def call(schema, full_prompt, **_kwargs):
        assert schema is LessonExtraction
        if prompts is not None:
            prompts.append(full_prompt)
        return extraction, {"tokens_in": 10, "tokens_out": 5}

    monkeypatch.setattr(steps, "structured_call", call)
    return steps.ideas(LESSON, item=None, provider="openai", model="m", prompt="Extrayez.",
                       params={"idea_types": types_file, "max_tokens": 100}, timeout=1)


def test_the_step_uses_the_prompt_and_the_checks_of_the_app(types_file, monkeypatch) -> None:
    prompts: list[str] = []
    result = _generate(types_file, monkeypatch, prompts=prompts)
    assert prompts[0].startswith("Extrayez.") and "- recit: Rappel du texte (summary: 2 à 4 phrases)" in prompts[0]
    assert "[P002] La Meguila" in prompts[0] and "## Pourim" in prompts[0]
    assert result["meta"]["validation"] == {
        "dropped_ideas": 1, "unknown_paragraph_ids": 1, "unknown_types": 1, "unknown_parts": 0, "verbatims_not_found": 1,
    }
    assert (result["tokens_in"], result["tokens_out"]) == (10, 5)


def test_the_output_is_read_back(output) -> None:
    extracted = bench_ideas.parse_output(output)
    assert extracted.central_question == "Pourquoi le Nom est-il absent ?"
    assert extracted.main_thread == "Du caché --> au dévoilé." and extracted.parts == {1: "La Meguila"}
    assert extracted.idea_types == TYPES and extracted.validation["dropped_ideas"] == 1
    assert [(i.id, i.idea_type, i.paragraph_ids, i.verbatim_found) for i in extracted.ideas] == [
        (1, "enseignement", ["P002"], True), (2, "recit", ["P002"], False), (3, None, ["P004"], True)]
    assert extracted.ideas[0].summary == "Le Nom de Hashem n'est pas cité."
    assert extracted.ideas[1].verbatim == "rassemble tout le peuple"
    assert "bench:" not in bench_ideas.visible_text(output) and output.startswith(bench_ideas.visible_text(output))
    judged = bench_ideas.generated_text(output)
    assert "ne cite pas le Nom" not in judged and "Le Nom de Hashem n'est pas cité." in judged
    with pytest.raises(ValueError):
        bench_ideas.parse_output("# Un texte")


def test_an_extraction_the_app_refuses_is_a_failure(types_file, monkeypatch) -> None:
    empty = EXTRACTION.model_copy(update={"ideas": []})
    with pytest.raises(steps.StepError, match="no usable idea") as error:
        _generate(types_file, monkeypatch, empty)
    assert error.value.tokens_in == 10  # the call was paid


def test_idea_types_file(types_file, tmp_path) -> None:
    key = steps.ideas_input_key(LESSON, {"idea_types": types_file})
    (tmp_path / "other.yaml").write_text("- {name: a, description: b, summary_size: c}\n", encoding="utf-8")
    assert steps.ideas_input_key(LESSON, {"idea_types": "other.yaml"}) != key  # new types -> new generation
    (tmp_path / "bad.yaml").write_text("- {name: a}\n", encoding="utf-8")
    for params, message in (({}, "required"), ({"idea_types": "no.yaml"}, "not found"), ({"idea_types": "bad.yaml"}, "entry 1")):
        with pytest.raises(ValueError, match=message):
            bench_ideas.load_idea_types(params)


def test_idea_format(output) -> None:
    metric = get_metric_module("idea_format")
    result = metric.compute(output, input_text=LESSON)
    assert result.value == pytest.approx(1 / 4)  # only the first idea is correct; one was dropped
    details = result.details
    assert (details["ideas"], details["dropped_ideas"]) == (3, 1)
    assert details["verbatim_found"] == pytest.approx(2 / 3)
    assert details["length_ok"] == pytest.approx(1 / 2)  # "recit" asks for 2 sentences, no size for an unknown type
    assert details["paragraphs_cited"] == pytest.approx(2 / 3) and details["uncited_paragraphs"] == ["P003"]


@pytest.mark.parametrize("text, count", [("", 0), ("Un.", 1), ("Un. Deux ! Trois", 3), ("« Un ? » Deux…", 2), ("3.5 ans", 1)])
def test_count_sentences(text: str, count: int) -> None:
    assert get_metric_module("idea_format").count_sentences(text) == count


def _support(number: int, verdict: str, quote: str | None, expected_type: str | None = None) -> dict:
    return {"id": number, "verdict": verdict, "source_quote": quote, "explanation": "", "expected_type": expected_type}


def test_idea_support(output) -> None:
    metric = get_metric_module("idea_support")
    judge = FakeJudge({"verdicts": [
        _support(1, "supported", "La Meguila ne cite pas le Nom de Hashem", "recit"),
        _support(2, "supported", "Le jeûne d'Esther rassemble tout le peuple"),  # in P003, the idea cites P002
        _support(3, "supported", "une phrase que personne n'a jamais dite dans ce cours", "nimporte"),
    ]})
    result = metric.compute(output, input_text=LESSON, options={}, judge=judge)
    assert "[P003] Le jeûne" in judge.prompts[0] and "- recit: Rappel du texte" in judge.prompts[0]
    assert [row["verdict"] for row in result.details["rows"]] == ["supported", "misplaced", "unverified"]
    assert result.details["rows"][1]["evidence"] == ["P003"]
    assert result.value == pytest.approx(1.5 / 3) and result.details["unsupported"] == 1
    # 1: a better type exists; 2: fine; 3: its type is not in the list
    assert result.details["type_accuracy"] == pytest.approx(1 / 3)
    # An idea without verdict is not counted as supported.
    assert metric.score({"verdicts": []}, output, input_text=LESSON).value == 0


def test_idea_support_is_judged_by_batches(output) -> None:
    metric = get_metric_module("idea_support")
    judge = FakeJudge({"verdicts": [_support(1, "invented", None)]}, {"verdicts": [_support(3, "invented", None)]})
    judgment = metric.judge(output, input_text=LESSON, options={"ideas_per_call": 2}, judge=judge)
    assert [verdict["id"] for verdict in judgment["verdicts"]] == [1, 3]
    assert metric.estimate_tokens("", input_text=LESSON, item=None, options={})[1] > 0  # not generated yet


def test_idea_coverage_of_a_list_of_ideas(output) -> None:
    metric = get_metric_module("idea_coverage")
    options = dict(metric_specs({"metrics": ["idea_coverage"]}, "ideas"))["idea_coverage"]
    assert options == {"task": "ideas"}
    element = [{"element": "x", "status": "present"}]
    judge = FakeJudge({"verdicts": [
        {"id": 1, "elements": element, "verdict": "present", "missing": None, "quotes": ["Le Nom de Hashem n'est pas cité"]},
        {"id": 2, "elements": [], "verdict": "absent", "missing": "x", "quotes": []},
    ]})
    item = SimpleNamespace(ideas=None, keypoints=GOLD)  # full lesson: the key points are the expected ideas
    result = metric.compute(output, input_text=LESSON, options=options, item=item, judge=judge)
    assert result.value == pytest.approx(3 / 4)
    prompt = judge.prompts[0]
    assert "edited version" not in prompt.lower() and "Expected ideas:\n1. Le Nom est absent." in prompt
    assert "Extracted ideas:\n**Question" in prompt and "bench:" not in prompt and "ne cite pas le Nom" not in prompt
    quote = result.details["verdicts"][0]["quotes"][0]
    assert bench_ideas.visible_text(output)[quote["start"]:quote["end"]] == "Le Nom de Hashem n'est pas cité"
    # The other tasks keep their prompt and only use edited_ideas.yaml.
    assert metric.judge_inputs(item, {}) == [] and len(metric.judge_inputs(item, options)) == 2


def test_the_quality_rubric_reads_a_list_of_ideas(output) -> None:
    metric = get_metric_module("judge_rubric")
    options = {"rubric": "rubrics/ideas_quality.yaml", "task": "ideas"}
    assert metric.check_options(options) == [] and metric.check_options({**options, "task": "x"}) != []
    prompt = metric._prompt(output, LESSON, options)
    assert "ideas extracted from a Jewish studies lesson" in prompt and "bench:" not in prompt
    assert "Text of the lesson:\n# Pourim" in prompt and "Transcript of the lesson" not in prompt
    assert "Transcript of the lesson" in metric._prompt("x", LESSON, {"rubric": options["rubric"]})


@pytest.fixture
def campaign(tmp_path, types_file, monkeypatch) -> dict:
    """A campaign of the task `ideas` on one full lesson, in a temporary bench folder."""
    from bench import dataset
    from bench.review_app import data as review_data

    folder = tmp_path / "data" / "full" / "lesson"
    folder.mkdir(parents=True)
    (folder / "meta.yaml").write_text("lesson: L\nlesson_id: x\n", encoding="utf-8")
    (folder / "edited.md").write_text(LESSON, encoding="utf-8")
    (folder / "edited_ideas.yaml").write_text(
        "- {id: 1, text: Le Nom est absent., importance: high}\n", encoding="utf-8")
    (tmp_path / "prompt.md").write_text("Extrayez.", encoding="utf-8")
    (tmp_path / "configs").mkdir()
    config = tmp_path / "configs" / "c.yaml"
    config.write_text("""
dataset: {full: [data/full/lesson]}
dataset_version: v1
output_db: bench.sqlite
models: {m: {id: openai/gpt-6-luna, provider: openrouter, params: {max_tokens: 100}}}
steps:
  ideas:
    prompts: [prompt.md]
    models: [m]
    params: {idea_types: types.yaml}
    metrics: [idea_format, idea_support]
judge: {model: openai/gpt-6-luna, provider: openrouter}
budget: {max_usd: 1}
""", encoding="utf-8")
    for module in (dataset, run, review_data):
        monkeypatch.setattr(module, "BENCH_DIR", tmp_path)
    monkeypatch.setattr(review_data, "CONFIG_DIR", tmp_path / "configs")
    monkeypatch.setattr(run, "load_pricing", lambda: run.Pricing(Path("p"), {("openai/gpt-6-luna", None): (1.0, 1.0)}, []))
    review_data._cache.clear()
    yield {"path": config, "config": run.load_config(config), "root": tmp_path}
    review_data._cache.clear()


def _errors(campaign: dict, items, **changes) -> list[str]:
    step = {**campaign["config"]["steps"]["ideas"], **changes}
    config = {**campaign["config"], "steps": {"ideas": step}}
    return [issue.message for issue in run.validate_config(config, items) if issue.level == "error"]


def test_a_campaign_is_checked_run_and_shown(campaign, monkeypatch) -> None:
    config = campaign["config"]
    items, _ = load_dataset(config, {"ideas"})
    assert [issue.message for issue in items[0].issues if issue.level == "error"] == []  # no corrected.md needed
    assert _errors(campaign, items) == []
    assert any("idea_types" in message for message in _errors(campaign, items, params={}))
    assert any("edited text" in message for message in _errors(campaign, items, input_source="raw"))
    assert any("does not apply" in message for message in _errors(campaign, items, metrics=["length_ratio"]))

    monkeypatch.setattr(steps, "structured_call", lambda *_args, **_kwargs: (EXTRACTION, {"tokens_in": 10, "tokens_out": 5}))
    db = BenchDB(campaign["root"] / "bench.sqlite")
    try:
        job = run.Planner(config, items, db).plan(["ideas"], None, None)[0][0]
        assert job.input_text == LESSON and job.est_tokens_in > 0 and job.cached_id is None
        run_id = db.start_run(campaign="c", config_path=str(campaign["path"]), config_hash="x", dataset_version="v1",
                              git_commit=None, args={}, estimated_usd=0.0)
        db.save_prompt(run.sha256(job.prompt), job.prompt_path, job.prompt)
        db.add_generation(run_id, run.generation_record(job, run.execute(job)))
        jobs = run.Planner(config, items, db).plan(["ideas"], None, None)[0]
        assert jobs[0].cached_id is not None
        summary = run.score_jobs(config, jobs, db)
        assert summary.errors == {} and summary.scores == 1  # idea_support is a judge metric
        db.finish_run(run_id, "completed", 0.0)
    finally:
        db.close()

    detail = data.lesson_detail("c", "ideas", "lesson")
    assert detail["task"] == "ideas" and detail["gold_file"] == "edited_ideas.yaml"
    assert "Le Nom est absent." in detail["gold"] and detail["paragraphs"]["P002"].startswith("La Meguila")
    assert "bench:" not in detail["outputs"][0]["output"] and detail["outputs"][0]["scores"][0]["metric"] == "idea_format"
    row = data.step_detail("c", "ideas")
    assert row["task"] == "ideas"
