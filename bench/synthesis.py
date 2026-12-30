"""Faithfulness of a multi-document synthesis, section by section.

A valid reference does not prove that the claim is supported: this tool checks that each claim of
a section is supported by the lesson paragraphs that the section cites, and that it cites the right
one. Input: the Markdown export of a synthesis **with the cited paragraphs** (made by
services/synthesis/export.py), so the app database is not read.

    python -m bench.synthesis export.md --config bench/configs/<campaign>.yaml

Only the `judge` section of the campaign file is used. For each section:
1. the `faithfulness` metric (split into claims, check, Sefaria references), with prompts adapted
   to a synthesis and the cited paragraphs as the source;
2. without any call: the paragraph where the judge found the evidence of a supported claim is
   compared with the citations of the claim. `misplaced`: the evidence is in another paragraph than
   the cited ones; `uncited`: no citation after the claim in its paragraph. They are to be checked
   by a person (two lessons can say the same thing) and do not change the faithfulness value.

The judgments are stored in results/synthesis/<name>.json and reused while the text, the cited
paragraphs and the judge are the same. The report is written in reports/<name>_faithfulness.md, and the
same results with the texts in results/synthesis/views/<name>.json, for the review app.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any, Optional

from bench.judge import JudgeCalls, JudgeModel, QuoteIndex
from bench.metrics import MetricResult, faithfulness
from bench.run import BENCH_DIR, confirm, load_config, load_pricing

SPLIT_PROMPT = faithfulness.SPLIT_PROMPT.replace(
    "(the edited version of a Jewish studies lesson, in French)",
    "(a section of a synthesis of several Jewish studies lessons, in French)",
)
CHECK_PROMPT = """The text below is a section of a synthesis written from several Jewish studies lessons. The
"source" is made of the paragraphs of these lessons that the section cites; "the Rav" is the speaker
of the lesson a paragraph comes from, and "the edited version" is the synthesis. A claim that
combines several paragraphs is supported when each of its parts is.

""" + faithfulness.CHECK_PROMPT.replace(
    "against the transcript of the lesson (the source)", "against the cited paragraphs (the source)"
).replace("Source (transcript of the lesson):", "Source (paragraphs cited by the section):")

_CITATION = re.compile(r"[ \t]*\[(\d+)\]")
_ENDNOTE = re.compile(r"^\[(\d+)\] (.*)$")
_SOURCES_HEADING = re.compile(r"^## Sources\s*$", re.MULTILINE)


@dataclass
class Section:
    title: str
    text: str                                        # without the citations
    citations: list[tuple[int, int]]                 # (position in text, number)
    sources: dict[int, str] = field(default_factory=dict)  # number -> cited paragraph
    labels: dict[int, str] = field(default_factory=dict)   # number -> "lesson title, § n"

    @property
    def source_text(self) -> str:
        return "\n\n".join(self.sources.values())


def _extract_citations(content: str) -> tuple[str, list[tuple[int, int]]]:
    text, citations, cursor = "", [], 0
    for match in _CITATION.finditer(content):
        text += content[cursor:match.start()]
        citations.append((len(text), int(match[1])))
        cursor = match.end()
    return text + content[cursor:], citations


def parse_export(markdown: str) -> list[Section]:
    """Sections of the export with the paragraphs they cite."""
    headings = list(_SOURCES_HEADING.finditer(markdown))
    if not headings:
        raise ValueError("no '## Sources' heading: is this the Markdown export of a synthesis?")
    body, notes = markdown[:headings[-1].start()], markdown[headings[-1].end():]

    paragraphs: dict[int, str] = {}
    labels: dict[int, str] = {}
    number: Optional[int] = None
    for line in notes.splitlines():
        note = _ENDNOTE.match(line)
        if note:
            number = int(note[1])
            labels[number] = note[2].strip()
        elif line.startswith("> ") and number is not None:
            paragraphs[number] = line[2:].strip()
    if not paragraphs:
        raise ValueError("the export does not contain the cited paragraphs: export again with this option")

    sections: list[Section] = []
    # The body is cut at chapters, sections and page breaks; only sections have a text.
    for block in re.split(r"^(?=#{1,3} )|^---\s*$", body, flags=re.MULTILINE):
        if not block.startswith("### "):
            continue
        title, _, content = block[4:].partition("\n")
        text, citations = _extract_citations(content.strip())
        cited = {n: paragraphs[n] for _, n in citations if n in paragraphs}
        sections.append(Section(title.strip(), text, citations, cited, {n: labels[n] for n in cited}))
    if not sections:
        raise ValueError("no section found in the export")
    return sections


def claim_citations(section: Section, start: int, end: int) -> set[int]:
    """Citations inside an excerpt of the text, else the next ones in the same paragraph."""
    inside = {number for position, number in section.citations if start < position <= end}
    if inside:
        return inside
    paragraph_end = section.text.find("\n\n", end)
    limit = len(section.text) if paragraph_end == -1 else paragraph_end
    following = [(position, number) for position, number in section.citations if end < position <= limit]
    return {number for position, number in following if position == following[0][0]}


def evidence_numbers(indexes: dict[int, QuoteIndex], quote: Optional[str]) -> list[int]:
    """Numbers of the cited paragraphs that contain the quote."""
    return [number for number, index in indexes.items() if quote and index.locate(quote)]


def check_citations(section: Section, judgment: dict) -> dict[str, Any]:
    """Compare the evidence of the supported claims with their citations."""
    text_index = QuoteIndex(section.text)
    indexes = {number: QuoteIndex(text) for number, text in section.sources.items()}
    verdicts = {verdict["id"]: verdict for verdict in judgment["verdicts"]}
    result: dict[str, Any] = {"checked": 0, "misplaced": [], "uncited": []}
    for claim in judgment["claims"]:
        verdict = verdicts.get(claim["id"])
        location = text_index.locate(claim["output_quote"])
        if verdict is None or verdict["verdict"] != "supported" or location is None:
            continue
        evidence = evidence_numbers(indexes, verdict["source_quote"])
        if not evidence:
            continue  # already reported as unverified
        result["checked"] += 1
        cited = claim_citations(section, location["start"], location["end"])
        entry = {"id": claim["id"], "claim": claim["claim"], "cited": sorted(cited), "evidence": evidence,
                 "output_quote": claim["output_quote"], "source_quote": verdict["source_quote"],
                 "start": location["start"], "end": location["end"]}
        if not cited:
            result["uncited"].append(entry)
        elif not cited & set(evidence):
            result["misplaced"].append(entry)
    return result


def judge_section(section: Section, options: dict, judge: Any) -> dict:
    return faithfulness.judge(section.text, input_text=section.source_text, options=options, judge=judge,
                              split_prompt=SPLIT_PROMPT, check_prompt=CHECK_PROMPT)


def score_section(section: Section, judgment: dict, options: dict) -> tuple[MetricResult, dict[str, Any]]:
    if not section.sources:
        # Nothing to check against: no claim of this section is supported by a citation.
        return MetricResult(0.0, {"claims": 0, "penalized": 0, "issues": []}), check_citations(section, judgment)
    result = faithfulness.score(judgment, section.text, input_text=section.source_text, options=options)
    return result, check_citations(section, judgment)


def _numbers(values: list[int]) -> str:
    return "".join(f"[{value}]" for value in values)


def build_report(name: str, judge_id: str, rows: list[tuple[Section, MetricResult, dict[str, Any]]]) -> str:
    claims = sum(result.details["claims"] for _, result, _ in rows)
    penalized = sum(result.details.get("penalized", 0) for _, result, _ in rows)
    lines = [f"# Faithfulness: {name}", "", f"Judge: {judge_id}", ""]
    if claims:
        lines += [f"**{1 - penalized / claims:.1%}** of the {claims} claims are not penalized.", ""]
    lines += ["| Section | Claims | Faithfulness | Penalized | Misplaced citations | Uncited claims |",
              "|---|---|---|---|---|---|"]
    for section, result, citations in rows:
        value = "no source" if not section.sources else "–" if result.value is None else f"{result.value:.1%}"
        title = section.title.replace("|", "\\|")
        lines.append(f"| {title} | {result.details['claims']} | {value} | {result.details.get('penalized', 0)} "
                     f"| {len(citations['misplaced'])} | {len(citations['uncited'])} |")
    for section, result, citations in rows:
        issues = result.details.get("issues") or []
        if not issues and not citations["misplaced"] and not citations["uncited"]:
            continue
        lines += ["", f"## {section.title}", ""]
        for issue in issues:
            mark = "" if issue["penalized"] else " (not penalized)"
            lines.append(f"- **{issue['category']}**{mark}: {issue['claim']} {issue['explanation']}".rstrip())
        for entry in citations["misplaced"]:
            lines.append(f"- **misplaced citation**: {entry['claim']} Cited {_numbers(entry['cited'])}, "
                         f"found in {_numbers(entry['evidence'])}.")
        for entry in citations["uncited"]:
            lines.append(f"- **uncited**: {entry['claim']} Found in {_numbers(entry['evidence'])}.")
    return "\n".join(lines) + "\n"


def section_view(section: Section, scored: Optional[tuple[MetricResult, dict[str, Any]]]) -> dict[str, Any]:
    """A section with its texts and findings, for the review app. `scored` is None when the judge failed."""
    result, citations = scored or (MetricResult(None, {}), {"checked": 0, "misplaced": [], "uncited": []})
    indexes = {number: QuoteIndex(text) for number, text in section.sources.items()}
    issues = [{**issue, "evidence": evidence_numbers(indexes, issue["source_quote"])}
              for issue in result.details.get("issues") or []]
    return {
        "title": section.title,
        "status": "not_judged" if scored is None else "judged" if section.sources else "no_source",
        "value": result.value if section.sources else None,
        "claims": result.details.get("claims", 0),
        "penalized": result.details.get("penalized", 0),
        "text": section.text,
        "citations": [{"position": position, "number": number} for position, number in section.citations],
        "sources": [{"number": number, "label": section.labels.get(number, ""), "text": text}
                    for number, text in sorted(section.sources.items())],
        "issues": issues,
        "highlights": result.details.get("highlights") or [],
        "misplaced": citations["misplaced"],
        "uncited": citations["uncited"],
    }


def build_view(name: str, config: dict, config_path: Path, judge: JudgeModel, sections_total: int,
               sections: list[dict[str, Any]]) -> dict[str, Any]:
    """Content of results/synthesis/views/<name>.json: `summary` (list of the syntheses) and `sections`."""
    claims = sum(section["claims"] for section in sections)
    penalized = sum(section["penalized"] for section in sections)
    return {
        "summary": {
            "name": name,
            "campaign": (config.get("campaign") or {}).get("name", config_path.stem),
            "config": config_path.name,
            "judge": {"model": judge.model_id, "provider": judge.provider},
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sections_total": sections_total,
            "sections": len(sections),
            "not_judged": sum(section["status"] == "not_judged" for section in sections),
            "claims": claims,
            "penalized": penalized,
            "value": 1 - penalized / claims if claims else None,
            "misplaced": sum(len(section["misplaced"]) for section in sections),
            "uncited": sum(len(section["uncited"]) for section in sections),
        },
        "sections": sections,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench.synthesis",
                                     description="Check that the claims of a synthesis are supported.")
    parser.add_argument("export", type=Path, help="Markdown export of a synthesis, with the cited paragraphs")
    parser.add_argument("--config", type=Path, required=True, help="campaign file whose `judge` section is used")
    parser.add_argument("--limit", type=int, help="number of sections (quick test)")
    parser.add_argument("--workers", type=int, default=4, help="sections judged in parallel (default 4)")
    parser.add_argument("--no-sefaria", action="store_true", help="do not check the cited references on Sefaria")
    parser.add_argument("--flex", action="store_true", help="OpenRouter flex tier, if the judge has one")
    parser.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    for path in (args.export, args.config):
        if not path.is_file():
            parser.error(f"file not found: {path}")
    config = load_config(args.config)
    if not (config.get("judge") or {}).get("model"):
        parser.error(f"no judge model in {args.config}")
    try:
        all_sections = parse_export(args.export.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        parser.error(str(error))
    sections = all_sections[:args.limit]

    judge = JudgeModel.from_config(config, load_pricing(), flex=args.flex)
    options = {"verify_references": not args.no_sefaria}
    signatures = [judge.signature("synthesis_faithfulness", faithfulness.VERSION, options,
                                  [SPLIT_PROMPT, CHECK_PROMPT, section.text, section.source_text])
                  for section in sections]
    results_path = BENCH_DIR / "results" / "synthesis" / f"{args.export.stem}.json"
    judgments: dict[str, dict] = (
        json.loads(results_path.read_text(encoding="utf-8")) if results_path.is_file() else {}
    )

    to_judge = [(section, signature) for section, signature in zip(sections, signatures)
                if section.sources and signature not in judgments]
    if to_judge:
        estimates = [faithfulness.estimate_tokens(section.text, input_text=section.source_text, item=None,
                                                  options=options) for section, _ in to_judge]
        cost = judge.cost(sum(e[0] for e in estimates), sum(e[1] for e in estimates))
        cost_text = "unknown (no price in pricing.yaml)" if cost is None else f"${cost:.4f}"
        print(f"{len(to_judge)} of {len(sections)} sections to judge with {judge.model_id}, "
              f"estimated cost {cost_text} (reasoning tokens not included)")
        if not args.yes and not confirm("Continue?"):
            return 1

    failed = 0
    results_path.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(judge_section, section, options, JudgeCalls(judge)): (section, signature)
                   for section, signature in to_judge}
        for future in as_completed(futures):
            section, signature = futures[future]
            try:
                judgments[signature] = future.result()
            except Exception as error:
                failed += 1
                print(f"  FAILED {section.title}: {type(error).__name__}: {error}")
                continue
            # Saved one by one: a second run only judges the missing sections.
            results_path.write_text(json.dumps(judgments, ensure_ascii=False), encoding="utf-8")
            print(f"  ok     {section.title}")

    empty: dict = {"claims": [], "verdicts": [], "references": []}
    scored = [score_section(section, judgments.get(signature, empty), options)
              if signature in judgments or not section.sources else None
              for section, signature in zip(sections, signatures)]
    rows = [(section, *scores) for section, scores in zip(sections, scored) if scores is not None]
    report_path = BENCH_DIR / "reports" / f"{args.export.stem}_faithfulness.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(build_report(args.export.stem, judge.model_id, rows), encoding="utf-8")
    view = build_view(args.export.stem, config, args.config, judge, len(all_sections),
                      [section_view(section, scores) for section, scores in zip(sections, scored)])
    view_path = results_path.parent / "views" / f"{args.export.stem}.json"
    view_path.parent.mkdir(exist_ok=True)
    view_path.write_text(json.dumps(view, ensure_ascii=False), encoding="utf-8")
    print(f"Report: {report_path}" + (f" ({failed} sections failed: run again)" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
