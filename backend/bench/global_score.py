"""Global score of a step: weighted mean of normalized metric columns, with gates (see README "Global score").

Defined in the campaign, at the top level (applies to every step that has all its components) or
under a step (wins over the top level):

    global_score:
      version: 1
      components:
        correction_judge_impact: {weight: 0.40, metric: correction_judge, scale: {best: 0, worst: 50}}
        hebrew_identification:   {weight: 0.20}
        lost_words:              {weight: 0.15}        # detail of chunk_integrity
      gates:
        chunk_failing:      {metric: chunk_integrity.failing, max: 0}
        hebrew_script_rate: {min: 0.98}

A component or a gate names a column of the step table: `metric` (the metric value), `metric.detail`
or `detail` alone when a single metric of the step reports it; `metric:` names it when the key is
only a label. Each component is normalized to [0, 1] (1 = best): `scale: {best, worst}` (or
`[best, worst]`), required for a column that is not a percentage; a percentage defaults to its
natural range (1 is best when higher is better, 0 otherwise). Values beyond the scale are clipped.

The score is the weighted mean of the components (weights are relative: divided by their sum); a
component without value (e.g. audience_detection on a lesson without audience, a judge not run yet)
is left out and the others re-weighted: the score is then flagged partial. A gate checks the raw
value of a column (`min` / `max`, in the unit of the stored value: 0.98 for 98 %); a candidate that
fails a gate keeps its score but is flagged and never shown as the best. Nothing is stored: the score
is computed from the table values (means over lessons of the means over repeats; per lesson in the
lesson matrix), so changing the weights costs nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from bench.review_app.metrics_table import Column

LABEL = "global_score"


class GlobalScoreError(ValueError):
    """Invalid `global_score` definition; `problems` lists every issue."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class Component:
    name: str
    index: int  # column index in the step columns
    weight: float
    best: float
    worst: float

    def normalize(self, value: float) -> float:
        return min(1.0, max(0.0, (value - self.worst) / (self.best - self.worst)))


@dataclass
class Gate:
    name: str
    index: int
    min: Optional[float]
    max: Optional[float]

    def passes(self, value: float) -> bool:
        return (self.min is None or value >= self.min) and (self.max is None or value <= self.max)

    def describe(self) -> str:
        bounds = []
        if self.min is not None:
            bounds.append(f">= {self.min:g}")
        if self.max is not None:
            bounds.append(f"<= {self.max:g}")
        return f"{self.name} {' and '.join(bounds)}"


@dataclass
class GlobalScore:
    version: Any
    components: list[Component]
    gates: list[Gate]
    labels: list[str]  # label of every step column, by index

    @property
    def title(self) -> str:
        return f"{LABEL} v{self.version}" if self.version is not None else LABEL

    def compute(self, values: list[Optional[float]]) -> dict:
        """values: one per step column (same order). -> {value, missing, gates_failed}."""
        total = weights = 0.0
        missing = []
        for component in self.components:
            value = values[component.index]
            if value is None:
                missing.append(component.name)
                continue
            total += component.weight * component.normalize(value)
            weights += component.weight
        failed = [g.describe() for g in self.gates if values[g.index] is not None and not g.passes(values[g.index])]
        return {"value": total / weights if weights else None, "missing": missing, "gates_failed": failed}

    def doc(self) -> str:
        total = sum(c.weight for c in self.components)
        lines = [f"Weighted mean of normalized columns (0 = worst, 100 % = best of each scale), {self.title}.", ""]
        for c in self.components:
            column = self.labels[c.index]
            lines.append(f"- {c.name} ({column}): weight {c.weight / total:.0%}, scale best {c.best:g} → worst {c.worst:g}")
        if self.gates:
            lines += ["", "Gates (a candidate failing one is flagged ✗ and never the best):"]
            lines += [f"- {g.describe()} ({self.labels[g.index]})" for g in self.gates]
        lines += ["", "Components without value are left out (score flagged partial *). Computed from the table values: "
                  "the means over lessons in the summary, the lesson values in the lesson matrix."]
        return "\n".join(lines)


def definition(config: dict, step_name: str) -> tuple[Optional[dict], bool]:
    """(raw definition, defined on the step) — the step's `global_score` wins over the campaign's."""
    step = (config.get("steps") or {}).get(step_name) or {}
    if isinstance(step, dict) and "global_score" in step:
        return step["global_score"], True
    return config.get("global_score"), False


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _resolve(reference: Any, columns: list[tuple[str, dict, Column]]) -> tuple[Optional[int], Optional[str]]:
    """Column index of `metric`, `metric.detail` or a `detail` reported by a single metric."""
    if not isinstance(reference, str) or not reference:
        return None, f"expected a column name, got {reference!r}"
    metric, _, detail = reference.partition(".")
    matches = [
        i for i, (name, _, column) in enumerate(columns)
        if (detail and name == metric and column.label == detail)
        or (not detail and column.label == reference)
    ]
    if not matches:
        return None, f"unknown column {reference!r}"
    if len(matches) > 1:
        owners = sorted({columns[i][0] for i in matches})
        return None, f"{reference!r} is reported by several metrics ({', '.join(owners)}): write metric.{reference}"
    return matches[0], None


def _scale(spec: dict, column: Column) -> tuple[Optional[tuple[float, float]], Optional[str]]:
    scale = spec.get("scale")
    if scale is None:
        if not column.percent or column.higher_is_better is None:
            return None, "needs a scale: {best, worst} (not a percentage)"
        return ((1.0, 0.0) if column.higher_is_better else (0.0, 1.0)), None
    if isinstance(scale, dict):
        best, worst = scale.get("best"), scale.get("worst")
    elif isinstance(scale, (list, tuple)) and len(scale) == 2:
        best, worst = scale
    else:
        return None, f"scale must be {{best, worst}} or [best, worst], got {scale!r}"
    if not _number(best) or not _number(worst) or best == worst:
        return None, f"scale best and worst must be two different numbers, got {scale!r}"
    return (float(best), float(worst)), None


def parse(raw: Any, columns: list[tuple[str, dict, Column]]) -> GlobalScore:
    """Validate a `global_score` definition against the columns of a step (metrics_table.columns)."""
    problems: list[str] = []
    if not isinstance(raw, dict):
        raise GlobalScoreError([f"expected a mapping, got {type(raw).__name__}"])
    unknown = set(raw) - {"version", "components", "gates"}
    if unknown:
        problems.append(f"unknown keys: {', '.join(sorted(unknown))} (expected version, components, gates)")
    components: list[Component] = []
    specs = raw.get("components")
    if not isinstance(specs, dict) or not specs:
        problems.append("components: expected a non-empty mapping {name: {weight, metric?, scale?}}")
        specs = {}
    for name, spec in specs.items():
        spec = spec if isinstance(spec, dict) else {"weight": spec}
        extra = set(spec) - {"weight", "metric", "scale"}
        if extra:
            problems.append(f"component {name}: unknown keys: {', '.join(sorted(extra))}")
        weight = spec.get("weight")
        if not _number(weight) or weight <= 0:
            problems.append(f"component {name}: weight must be a number > 0, got {weight!r}")
            continue
        index, problem = _resolve(spec.get("metric", name), columns)
        if problem:
            problems.append(f"component {name}: {problem}")
            continue
        scale, problem = _scale(spec, columns[index][2])
        if problem:
            problems.append(f"component {name} ({columns[index][2].label}): {problem}")
            continue
        components.append(Component(str(name), index, float(weight), *scale))
    gates: list[Gate] = []
    gate_specs = raw.get("gates") or {}
    if not isinstance(gate_specs, dict):
        problems.append("gates: expected a mapping {name: {metric?, min?, max?}}")
        gate_specs = {}
    for name, spec in gate_specs.items():
        if not isinstance(spec, dict):
            problems.append(f"gate {name}: expected {{min?, max?, metric?}}, got {spec!r}")
            continue
        extra = set(spec) - {"metric", "min", "max"}
        if extra:
            problems.append(f"gate {name}: unknown keys: {', '.join(sorted(extra))}")
        low, high = spec.get("min"), spec.get("max")
        if (low is None and high is None) or any(v is not None and not _number(v) for v in (low, high)):
            problems.append(f"gate {name}: needs a number min and / or max")
            continue
        index, problem = _resolve(spec.get("metric", name), columns)
        if problem:
            problems.append(f"gate {name}: {problem}")
            continue
        gates.append(Gate(str(name), index, low, high))
    if problems:
        raise GlobalScoreError(problems)
    labels = [name if column.label == name else f"{name}.{column.label}" for name, _, column in columns]
    return GlobalScore(raw.get("version"), components, gates, labels)


def for_step(config: dict, step_name: str, columns: list[tuple[str, dict, Column]]) -> Optional[GlobalScore]:
    """The global score of a step, None when it has none. A campaign-level definition whose columns
    the step lacks does not apply to it; a step-level definition must be valid (else raises)."""
    raw, on_step = definition(config, step_name)
    if raw is None:
        return None
    try:
        return parse(raw, columns)
    except GlobalScoreError:
        if on_step:
            raise
        return None


def column_meta(score: GlobalScore) -> dict:
    """Column of the review app tables (same shape as data._column_meta)."""
    return {
        "metric": LABEL, "options": "{}", "label": LABEL, "title": score.title, "detail": False,
        "higher_is_better": True, "percent": True, "digits": 1, "judge": False, "global": True,
        "summary": f"Weighted mean of {len(score.components)} normalized metrics"
                   + (f", with {len(score.gates)} gate(s)" if score.gates else ""),
        "unit": "% of the best possible (each component normalized to 0-1 on its scale)",
        "doc": score.doc(),
    }
