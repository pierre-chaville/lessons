"""Faithfulness of a synthesis: parsing of the export, citations of the claims, report (no LLM call)."""

import json

from fastapi.testclient import TestClient
import pytest

from bench import synthesis
from bench.metrics import faithfulness
from bench.review_app import api, synthesis_view
from app.schemas.synthesis import (
    PublishedChapter,
    PublishedSection,
    PublishedSynthesis,
    SynthesisCitation,
    SynthesisLessonReference,
)
from app.services.synthesis_export import build_synthesis_markdown

TEXT = """La joie de Pourim vient du renversement [E1:P001]. Amalek représente le doute [E1:P002][E2:P001].

Le jeûne d'Esther rappelle celui du peuple. Mordekhaï refuse de se prosterner [E1:P001]."""
PARAGRAPHS = {
    "E1:P001": "À Pourim, la joie vient du renversement de la situation, et Mordekhaï refuse de se prosterner.",
    "E1:P002": "Amalek a la même valeur numérique que le mot doute.",
    "E2:P001": "Le jeûne d'Esther rappelle le jeûne de tout le peuple juif.",
}


def _export(with_paragraphs: bool = True) -> str:
    document = PublishedSynthesis(
        booklet_id=1,
        title="Pourim",
        updated_at="2026-12-26T10:00:00",
        chapters=[
            PublishedChapter(
                id=1,
                title="C1",
                sections=[
                    PublishedSection(id=1, title="La joie", content=TEXT),
                    PublishedSection(id=2, title="Sans source", content="## Intertitre\n\nRien."),
                ],
            )
        ],
        citations=[
            SynthesisCitation(reference=reference, number=number, lesson_id=1, text=text)
            for number, (reference, text) in enumerate(PARAGRAPHS.items(), start=1)
        ],
        lessons=[SynthesisLessonReference(id=1, hashid="h", title="L1")],
        hebrew_terms=[],
    )
    return build_synthesis_markdown(
        document, language="fr", include_table_of_contents=True, include_cited_paragraphs=with_paragraphs
    )


def _claim(quote: str) -> dict:
    return {"claim": quote, "output_quote": quote}


def _verdict(number: int, verdict: str, source_quote: str | None) -> dict:
    return {
        "id": number, "verdict": verdict, "subtype": None, "source_quote": source_quote,
        "explanation": "", "severity": "minor", "believes": None, "reference": None,
    }


ANSWERS = [
    {"claims": [
        _claim("La joie de Pourim vient du renversement"),
        _claim("Amalek représente le doute"),
        _claim("Le jeûne d'Esther rappelle celui du peuple."),
        _claim("Mordekhaï refuse de se prosterner"),
    ]},
    {"verdicts": [
        _verdict(1, "supported", "la joie vient du renversement de la situation"),
        _verdict(2, "extrapolation", "Amalek a la même valeur numérique que le mot doute"),
        # The citation that follows is [1], but the evidence is in [3].
        _verdict(3, "supported", "Le jeûne d'Esther rappelle le jeûne de tout le peuple juif"),
        _verdict(4, "supported", "Mordekhaï refuse de se prosterner"),
    ]},
]


class FakeJudge:
    def __init__(self) -> None:
        self.answers = list(ANSWERS)
        self.prompts: list[str] = []

    def ask(self, schema, prompt: str):
        self.prompts.append(prompt)
        return schema.model_validate(self.answers.pop(0))


def test_the_export_of_the_app_is_parsed() -> None:
    first, second = synthesis.parse_export(_export())
    assert first.title == "La joie" and "[" not in first.text
    assert [number for _, number in first.citations] == [1, 2, 3, 1]
    assert first.sources == {1: PARAGRAPHS["E1:P001"], 2: PARAGRAPHS["E1:P002"], 3: PARAGRAPHS["E2:P001"]}
    assert second.text == "#### Intertitre\n\nRien." and second.sources == {}
    with pytest.raises(ValueError, match="cited paragraphs"):
        synthesis.parse_export(_export(with_paragraphs=False))
    with pytest.raises(ValueError, match="Sources"):
        synthesis.parse_export("# Un résumé")


def test_citations_of_a_claim() -> None:
    section = synthesis.parse_export(_export())[0]

    def cited(quote: str) -> set[int]:
        start = section.text.index(quote)
        return synthesis.claim_citations(section, start, start + len(quote))

    assert cited("vient du renversement") == {1}
    # With the final period, the citation is inside the excerpt.
    assert cited("vient du renversement.") == {1}
    assert cited("représente le") == {2, 3}
    assert cited("Le jeûne d'Esther") == {1}
    section.citations.pop()
    assert cited("Le jeûne d'Esther") == set()  # not the citations of another paragraph


def test_section_score_and_report() -> None:
    first, second = synthesis.parse_export(_export())
    judge = FakeJudge()
    judgment = synthesis.judge_section(first, {"verify_references": False}, judge)
    assert "section of a synthesis" in judge.prompts[0]
    assert "paragraphs cited by the section" in judge.prompts[1] and PARAGRAPHS["E2:P001"] in judge.prompts[1]
    result, citations = synthesis.score_section(first, judgment, {})
    assert result.value == pytest.approx(3 / 4)
    assert citations["checked"] == 3 and citations["uncited"] == []
    assert [(entry["cited"], entry["evidence"]) for entry in citations["misplaced"]] == [([1], [3])]

    empty = {"claims": [], "verdicts": [], "references": []}
    rows = [(first, result, citations), (second, *synthesis.score_section(second, empty, {}))]
    report = synthesis.build_report("pourim", "judge", rows)
    assert "**75.0%** of the 4 claims" in report
    assert "| La joie | 4 | 75.0% | 1 | 1 | 0 |" in report and "| Sans source | 0 | no source |" in report
    assert "Cited [1], found in [3]." in report


def test_the_prompts_are_adapted() -> None:
    # The replacements depend on the wording of the faithfulness prompts.
    assert "edited version of a Jewish studies lesson, in French" not in synthesis.SPLIT_PROMPT
    assert "transcript of the lesson" not in synthesis.CHECK_PROMPT
    assert "{output}" in synthesis.SPLIT_PROMPT
    assert "{source}" in synthesis.CHECK_PROMPT and "{claims}" in synthesis.CHECK_PROMPT


def test_a_second_run_reuses_the_judgments(tmp_path, monkeypatch) -> None:
    export, config = tmp_path / "pourim.md", tmp_path / "campaign.yaml"
    export.write_text(_export(), encoding="utf-8")
    config.write_text("judge: {model: m, provider: openai}\n", encoding="utf-8")
    judges: list[FakeJudge] = []

    def calls(_model) -> FakeJudge:
        judges.append(FakeJudge())
        return judges[-1]

    monkeypatch.setattr(synthesis, "BENCH_DIR", tmp_path)
    monkeypatch.setattr(synthesis, "JudgeCalls", calls)
    monkeypatch.setattr(faithfulness.sefaria, "fetch", lambda _reference: pytest.fail("no reference to check"))
    arguments = [str(export), "--config", str(config), "--yes"]
    assert synthesis.main(arguments) == 0
    assert synthesis.main(arguments) == 0
    assert len(judges) == 1
    assert len(json.loads((tmp_path / "results/synthesis/pourim.json").read_text(encoding="utf-8"))) == 1
    assert "75.0%" in (tmp_path / "reports/pourim_faithfulness.md").read_text(encoding="utf-8")

    monkeypatch.setattr(synthesis_view, "VIEWS_DIR", tmp_path / "results/synthesis/views")
    client = TestClient(api.app)
    summary = client.get("/api/syntheses").json()[0]
    assert (summary["name"], summary["config"], summary["value"]) == ("pourim", "campaign.yaml", 0.75)
    assert (summary["claims"], summary["penalized"], summary["misplaced"], summary["uncited"]) == (4, 1, 1, 0)
    first, second = client.get("/api/syntheses/pourim").json()["sections"]
    assert first["status"] == "judged" and second["status"] == "no_source" and second["value"] is None
    assert [source["label"] for source in first["sources"]] == ["L1, § 1", "L1, § 2", "L1, § 1"]
    assert first["issues"][0]["evidence"] == [2]
    misplaced = first["misplaced"][0]
    assert first["text"][misplaced["start"]:misplaced["end"]].startswith("Le jeûne d'Esther")
    assert client.get("/api/syntheses/other").status_code == 404


def test_a_failed_section_is_shown_as_not_judged(tmp_path, monkeypatch) -> None:
    class FailingJudge:
        def ask(self, schema, prompt: str):
            raise RuntimeError("unavailable")

    export, config = tmp_path / "pourim.md", tmp_path / "campaign.yaml"
    export.write_text(_export(), encoding="utf-8")
    config.write_text("judge: {model: m, provider: openai}\n", encoding="utf-8")
    monkeypatch.setattr(synthesis, "BENCH_DIR", tmp_path)
    monkeypatch.setattr(synthesis, "JudgeCalls", lambda _model: FailingJudge())
    assert synthesis.main([str(export), "--config", str(config), "--yes", "--limit", "1"]) == 1
    view = json.loads((tmp_path / "results/synthesis/views/pourim.json").read_text(encoding="utf-8"))
    assert view["sections"][0]["status"] == "not_judged" and view["summary"]["value"] is None
    assert (view["summary"]["not_judged"], view["summary"]["sections"], view["summary"]["sections_total"]) == (1, 1, 2)
