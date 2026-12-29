"""Ideas extracted from a lesson (task `ideas`): the output format of the step, shared by its adapter,
its metrics and the review app.

The output is a markdown text, readable as is and read back by `parse_output`:

    **Question centrale** : ...

    **Fil conducteur** : ...

    **Partie 1** : ...

    ### 1. <title of the idea>

    `<idea type>` · partie 1 · P003, P004

    <summary>

    > <verbatim>

    <!-- bench: {"idea_types": [...], "validation": {...}} -->

It holds what the app saves, i.e. the ideas after `app.services.lesson_ideas.validate_ideas`. The last
line keeps what the metrics need besides the ideas: the idea types given to the model and the report
of the validation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import functools
import json
from pathlib import Path
import re
from typing import Any, Optional

import yaml

from bench.dataset import BENCH_DIR, LessonItem

TASK = "ideas"
IDEA_TYPE_KEYS = ("name", "description", "summary_size")
UNKNOWN_TYPE = "type inconnu"
VERBATIM_NOT_FOUND = "verbatim introuvable"

_META = re.compile(r"\n*<!-- bench: (?P<json>.*) -->\s*$")
_VERBATIM = re.compile(r"^> .*\n?", re.MULTILINE)
_LABEL = re.compile(r"^\*\*(?P<label>Question centrale|Fil conducteur|Partie (?P<part>-?\d+))\*\* : (?P<text>.*)$")
_TITLE = re.compile(r"^### (?P<number>\d+)\. (?P<title>.*)$")
_INFO = re.compile(r"^`(?P<type>[^`]*)` · partie (?P<part>-?\d+) · (?P<paragraphs>P\d+(?:, P\d+)*)(?P<missing> · .+)?$")


# --------------------------------------------------------------------------- #
# Idea types (step param `idea_types`)
# --------------------------------------------------------------------------- #


@functools.lru_cache(maxsize=16)
def _load_types(path: str, _mtime: float) -> tuple[dict, ...]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"expected a list of {{{', '.join(IDEA_TYPE_KEYS)}}}")
    types = []
    for index, entry in enumerate(data, start=1):
        values = {key: str(entry.get(key) or "").strip() for key in IDEA_TYPE_KEYS} if isinstance(entry, dict) else {}
        if not all(values.values()) or not values:
            raise ValueError(f"entry {index}: {', '.join(IDEA_TYPE_KEYS)} are required")
        types.append(values)
    names = [entry["name"] for entry in types]
    if len(set(names)) != len(names):
        raise ValueError("duplicate type names")
    return tuple(types)


def load_idea_types(params: dict) -> list[dict]:
    """Types of the file named by the step param `idea_types` (path relative to bench/).
    ValueError when it is missing or invalid."""
    value = params.get("idea_types")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("'idea_types' is required (e.g. prompts/ideas/idea_types_V1.yaml)")
    path = BENCH_DIR / value
    if not path.is_file():
        raise ValueError(f"idea types file not found: {value}")
    try:
        return list(_load_types(str(path), path.stat().st_mtime))
    except (ValueError, yaml.YAMLError) as error:
        raise ValueError(f"{value}: {error}") from error


# --------------------------------------------------------------------------- #
# Output of the step
# --------------------------------------------------------------------------- #


@dataclass
class ExtractedIdea:
    id: int
    title: str
    idea_type: Optional[str]  # None: the model returned a type that is not in the list
    part_index: int
    paragraph_ids: list[str]
    verbatim_found: bool
    summary: str = ""
    verbatim: str = ""


@dataclass
class ExtractedIdeas:
    central_question: Optional[str] = None
    main_thread: str = ""
    parts: dict[int, str] = field(default_factory=dict)
    ideas: list[ExtractedIdea] = field(default_factory=list)
    idea_types: list[dict] = field(default_factory=list)
    validation: dict[str, int] = field(default_factory=dict)


def _line(text: str) -> str:
    return " ".join((text or "").split())


def render_output(central_question: Optional[str], main_thread: str, parts: list[Any], ideas: list[Any],
                  idea_types: list[dict], validation: dict[str, int]) -> str:
    """`parts` and `ideas`: as returned by app.services.lesson_ideas.validate_ideas."""
    blocks = [f"**Question centrale** : {_line(central_question)}"] if _line(central_question or "") else []
    blocks.append(f"**Fil conducteur** : {_line(main_thread)}")
    blocks += [f"**Partie {part.part_index}** : {_line(part.title)}" for part in parts]
    for idea in ideas:
        info = f"`{idea.idea_type or UNKNOWN_TYPE}` · partie {idea.part_index} · {', '.join(idea.paragraph_ids)}"
        if not idea.verbatim_found:
            info += f" · {VERBATIM_NOT_FOUND}"
        blocks += [f"### {idea.position}. {_line(idea.title)}", info, _line(idea.summary), f"> {_line(idea.verbatim)}"]
    # ">" is escaped so that no text can close the comment.
    meta = json.dumps({"idea_types": idea_types, "validation": validation}, ensure_ascii=False).replace(">", "\\u003e")
    return "\n\n".join(blocks) + f"\n\n<!-- bench: {meta} -->"


def parse_output(output: str) -> ExtractedIdeas:
    """The inverse of render_output. ValueError when the text is not an output of the step."""
    meta = _META.search(output or "")
    if meta is None:
        raise ValueError("not an output of the ideas step")
    result = ExtractedIdeas(**json.loads(meta["json"]))
    idea: Optional[ExtractedIdea] = None
    title: Optional[re.Match] = None
    for block in output[:meta.start()].split("\n\n"):
        if (match := _TITLE.match(block)):
            idea, title = None, match
        elif title is not None and (match := _INFO.match(block)):
            name = match["type"]
            idea = ExtractedIdea(int(title["number"]), title["title"], None if name == UNKNOWN_TYPE else name,
                                 int(match["part"]), match["paragraphs"].split(", "), match["missing"] is None)
            result.ideas.append(idea)
            title = None
        elif idea is not None and block.startswith(">") and idea.summary:
            idea.verbatim = block[1:].strip()
        elif idea is not None:
            idea.summary = block
        elif (match := _LABEL.match(block)):
            if match["part"] is not None:
                result.parts[int(match["part"])] = match["text"]
            elif match["label"] == "Question centrale":
                result.central_question = match["text"]
            else:
                result.main_thread = match["text"]
    return result


def visible_text(output: str) -> str:
    """The output without the technical last line (positions in the text are unchanged)."""
    return _META.sub("", output or "")


def generated_text(output: str) -> str:
    """What the model wrote itself, for the judges: neither the last line nor the verbatims (a quote
    of the lesson would make an idea look present although no summary explains it)."""
    return _VERBATIM.sub("", visible_text(output)).strip()


# --------------------------------------------------------------------------- #
# Input and gold
# --------------------------------------------------------------------------- #


def lesson_paragraphs(markdown: str) -> list[dict]:
    """Numbered paragraphs of the edited text, as the app sends them: {id, index, text, is_heading}."""
    from app.services.lesson_ideas import build_paragraphs

    return build_paragraphs(markdown)


def gold_ideas(item: Optional[LessonItem]) -> tuple[list[dict], Optional[str]]:
    """(ideas expected from the lesson, their file): edited_ideas.yaml, else the key points of the
    summary (full lessons)."""
    if item is not None and item.ideas:
        return item.ideas, "edited_ideas.yaml"
    if item is not None and getattr(item, "keypoints", None):
        return item.keypoints, "summary_keypoints.yaml"
    return [], None


def gold_markdown(item: LessonItem) -> str:
    """The expected ideas as a list, to be read next to the outputs."""
    return "\n".join(f"- **{idea['id']}** ({idea['importance']}) {_line(idea['text'])}" for idea in gold_ideas(item)[0])
