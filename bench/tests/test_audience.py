"""<audience> tags: dropped from the texts the other metrics compare, scored by audience_detection
(who speaks, word by word) and audience_judge (impact of the mistakes)."""

import pytest

from bench.dataset import LessonItem, parse_transcript
from bench.metrics import audience_detection, audience_judge, hebrew, wer_french
from bench.metrics.audience import labeled_words
from bench.metrics.hebrew import Glossary, analyze, tokens
from bench.metrics.text import segment_text, strip_audience_tags
from bench.score import TASK_METRIC_DEFAULTS, TASK_METRICS

GOLD = ("- [0s - 2s] Donc qu'est-ce qu'on a dit ? <audience>On a parlé de la גָּלוּת.</audience> C'est ça.\n"
        "- [2s - 4s] Il a choisi le גֵּיהִנֹּם. <audience>Non, le גָּלוּת.</audience> Non, d'abord le גָּלוּת.\n"
        "- [4s - 6s] Le גֵּיהִנֹּם n'est pas fait pour y rester.\n")


@pytest.fixture(autouse=True)
def no_app_glossary(monkeypatch):
    monkeypatch.setattr(hebrew, "_app_glossary_index", lambda: Glossary(()))
    analyze.cache_clear()
    yield
    analyze.cache_clear()


def chunked(*texts: str) -> str:
    """A multimodal output: one segment per 3 s chunk."""
    return "".join(f"- [{3 * i}s - {3 * i + 3}s] {t}\n" for i, t in enumerate(texts))


def test_tags_are_stripped_words_kept():
    assert strip_audience_tags("fin.<audience>Oui</audience> Bon") == "fin.Oui Bon"
    assert strip_audience_tags("fin<AUDIENCE>Oui</audience>") == "fin Oui"
    assert segment_text("[audience] Merci.") == "Merci."
    assert [t.text for t in tokens("a <audience>b</audience> c")] == ["a", "b", "c"]
    output = GOLD.replace("<audience>", "").replace("</audience>", "")
    result = wer_french.compute(output, reference=GOLD)
    assert result.value == 0 and result.details["errors"] == 0


def test_keep_audience_and_speaker_tag():
    assert segment_text("[audience] Merci.", keep_audience=True) == "<audience>Merci.</audience>"
    assert segment_text("[Rav] Merci.", keep_audience=True) == "Merci."


def test_labels_and_unbalanced_tags():
    def audience(text):
        return [w.text for w in labeled_words(text) if w.audience]

    assert audience("a <audience>b c</audience> d") == ["b", "c"]
    assert audience("a <audience>b c") == ["b", "c"]  # never closed: to the end
    assert audience("a b</audience> c <audience>d") == ["a", "b", "d"]  # never opened: from the start
    assert audience("<audience>a <audience>b</audience> c") == ["a", "b"]  # second opening ignored


def test_perfect_detection():
    output = chunked(
        "Donc qu'est-ce qu'on a dit ? <audience>On a parlé de la גָּלוּת.</audience> C'est ça.",
        "Il a choisi le גֵּיהִנֹּם. <audience>Non, le גָּלוּת.</audience> Non, d'abord le גָּלוּת. "
        "Le גֵּיהִנֹּם n'est pas fait pour y rester.",
    )
    result = audience_detection.compute(output, reference=GOLD, options={"align": "time"})
    assert result.value == 1 and result.details["alignment"] == "time"
    assert result.details["gold_interventions"] == 2 and result.details["detected_interventions"] == 2
    assert result.details["mistakes"] == []


def test_missed_false_and_boundary():
    output = chunked(
        "Donc qu'est-ce qu'on a dit ? <audience>On a parlé de la גָּלוּת. C'est ça.</audience>",  # boundary
        "Il a choisi le גֵּיהִנֹּם. Non, le גָּלוּת. Non, d'abord le גָּלוּת. "  # missed
        "<audience>Le גֵּיהִנֹּם n'est pas fait pour y rester.</audience>",  # false
    )
    d = audience_detection.compute(output, reference=GOLD, options={"align": "time"}).details
    assert (d["tp"], d["fp"], d["fn"]) == (6, 10, 3)
    assert d["missed_interventions"] == 1 and d["false_interventions"] == 1
    assert [(m["kind"], m["boundary"], m["gold"]) for m in d["mistakes"]] == [
        ("false", True, "C'est ça"),
        ("missed", False, "Non le גָּלוּת"),
        ("false", False, "Le גֵּיהִנֹּם n'est pas fait pour y rester"),
    ]


def test_no_audience_anywhere_is_undefined():
    plain = "- [0s - 3s] Le גֵּיהִנֹּם n'est pas fait pour y rester.\n"
    assert audience_detection.compute(plain, reference=plain).value is None
    tagged = "- [0s - 3s] <audience>Le גֵּיהִנֹּם n'est pas fait pour y rester.</audience>\n"
    assert audience_detection.compute(tagged, reference=plain).value == 0


def test_transcription_task_allows_and_aligns_by_time():
    assert {"audience_detection", "audience_judge"} <= set(TASK_METRICS["transcription"])
    assert TASK_METRIC_DEFAULTS["transcription"]["audience_judge"]["align"] == "time"


class FakeJudge:
    def __init__(self, verdicts):
        self.verdicts, self.prompts = verdicts, []

    def ask(self, schema, prompt):
        self.prompts.append(prompt)
        return schema(verdicts=self.verdicts)


def item() -> LessonItem:
    return LessonItem("x", "extracts", None, corrected=parse_transcript(GOLD)[0])


def test_judge_prompt_and_scoring():
    output = chunked(
        "Donc qu'est-ce qu'on a dit ? <audience>On a parlé de la גָּלוּת.</audience> C'est ça.",
        "Il a choisi le גֵּיהִנֹּם. Non, le גָּלוּת. Non, d'abord le גָּלוּת. "
        "<audience>Le גֵּיהִנֹּם n'est pas fait pour y rester.</audience>",
    )
    fake = FakeJudge([
        {"mistake_id": 1, "severity": 3, "who_is_right": "gold", "explanation": "a"},
        {"mistake_id": 2, "severity": 2, "who_is_right": "model", "explanation": "b"},
    ])
    result = audience_judge.compute(output, input_text="", item=item(), options={"align": "time"}, judge=fake)
    assert len(fake.prompts) == 1
    prompt = fake.prompts[0]
    assert "### Audio chunk [3s - 6s]" in prompt and "<audience>Non, le גָּלוּת.</audience>" in prompt
    assert "  1. audience words given to the Rav: gold «Non le גָּלוּת» / output «Non le גָּלוּת»" in prompt
    assert "  2. words of the Rav marked as audience" in prompt
    d = result.details
    assert d["critical"] == 1 and d["significant"] == 0 and d["gold_suspects"] == 1
    assert result.value == pytest.approx(3 * 1000 / d["gold_words"])


def test_judge_no_mistake_no_call():
    fake = FakeJudge([])
    result = audience_judge.compute(GOLD, input_text="", item=item(), options={}, judge=fake)
    assert fake.prompts == [] and result.value == 0
