"""Bench runner: validation, generation (with cache, cost estimate and budget), scoring.
Results are browsed with the review app (python -m bench.review_app).

Usage (from the repository root):
    python -m bench.run bench/configs/<campaign>.yaml --check       # validate config + dataset
    python -m bench.run bench/configs/<campaign>.yaml --dry-run     # calls to run + estimated cost
    python -m bench.run bench/configs/<campaign>.yaml [--limit N] [--steps ...] [--models ...]
    python -m bench.run bench/configs/<campaign>.yaml --only score  # or: --only generate
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import logging
import math
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

from bench.audio import AudioError, audio_input_key, ffmpeg, validate_audio
from bench.dataset import (
    AUDIO_TASKS, BENCH_DIR, TASK_DATASETS, Issue, LessonItem, describe, format_transcript, load_dataset,
    needs_audio,
)
from bench.db import BenchDB
from bench.ideas import load_idea_types
from bench.judge import (JudgeModel, JudgeSummary, calls_needed, is_judge_metric, plan_judge, print_judge_plan,
                         rescore_judged, run_judge)
from bench.metrics import get_metric_module
from bench.score import TASK_METRICS, metric_specs, reference_text, score_jobs
from bench.steps import (AUDIO_PROVIDERS, CACHE_NEUTRAL_PARAMS, PROVIDERS, SPEAKERS_DEFAULT, _app_speakers,
                         check_speakers_param, ideas_input_key, meta_speakers, reference_audio_seconds, speakers_input_key)

INPUT_SOURCES = ("raw", "gold", "pipeline")
PRICING_PATH = BENCH_DIR / "configs" / "pricing.yaml"
DEFAULTS = {"repeats": 1, "timeout_s": 180, "max_retries": 2, "input_source": "gold", "workers": 1}
RETRY_DELAY_S = 2

logger = logging.getLogger("bench")


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #


def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8-sig") as f:
        config = yaml.safe_load(f)
    if not isinstance(config, dict):
        raise ValueError(f"{path}: expected a mapping at top level")
    return config


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_price(price: Any) -> Optional[tuple[float, float]]:
    """`[in, out]` or `{input_per_mtok, output_per_mtok}` -> (in, out) in USD per million tokens."""
    if isinstance(price, dict):
        price = (price.get("input_per_mtok"), price.get("output_per_mtok"))
    if not isinstance(price, (list, tuple)) or len(price) != 2:
        return None
    try:
        values = float(price[0]), float(price[1])
    except (TypeError, ValueError):
        return None
    return values if min(values) >= 0 else None


def compute_cost(price: tuple[float, float], tokens_in: int, tokens_out: int, audio_tokens_in: int = 0,
                 audio_price: Optional[float] = None) -> float:
    """USD cost. `audio_tokens_in` is the audio part of `tokens_in`, at `audio_price` (USD per
    million tokens, default: the input price)."""
    audio_tokens_in = min(max(audio_tokens_in, 0), tokens_in)
    audio_rate = price[0] if audio_price is None else audio_price
    return ((tokens_in - audio_tokens_in) * price[0] + audio_tokens_in * audio_rate
            + tokens_out * price[1]) / 1_000_000


# Audio tokens per second of audio, for the estimate when pricing.yaml gives none (Gemini: 32).
DEFAULT_AUDIO_TOKENS_PER_SECOND = 32.0


@dataclass
class Pricing:
    """Prices of configs/pricing.yaml, shared by all campaigns: a list of
    `{id, price: [input, output], provider (optional), flex (optional), audio_price (optional),
    audio_tokens_per_second (optional)}` in USD per million tokens;
    `flex` = ratio of the flex price to the standard price (e.g. 0.5), when the model has a flex tier;
    `audio_price` = price of the audio input tokens (default: the input price);
    `audio_tokens_per_second` = audio tokens per second of audio, for the estimate (default 32)."""

    path: Path
    prices: dict[tuple[str, Optional[str]], tuple[float, float]]
    issues: list[Issue]
    flex_ratios: dict[tuple[str, Optional[str]], float] = field(default_factory=dict)
    audio_prices: dict[tuple[str, Optional[str]], float] = field(default_factory=dict)
    audio_rates: dict[tuple[str, Optional[str]], float] = field(default_factory=dict)

    def _key(self, table: dict, model_id: str, provider: Optional[str]) -> Optional[tuple]:
        """Entry with this id and provider, else the entry with this id and no provider."""
        key = (model_id, str(provider).lower() if provider else None)
        if key in table:
            return key
        return (model_id, None) if (model_id, None) in table else None

    def flex_ratio(self, model_id: str, provider: Optional[str]) -> Optional[float]:
        key = self._key(self.prices, model_id, provider)
        return self.flex_ratios.get(key) if key else None

    def flex_available(self, model_id: str, provider: Optional[str]) -> bool:
        """Flex calls go through OpenRouter (service_tier "flex"), for models with a flex ratio."""
        return str(provider or "").lower() == "openrouter" and self.flex_ratio(model_id, provider) is not None

    def price(self, model_id: str, provider: Optional[str], flex: bool = False) -> Optional[tuple[float, float]]:
        """Standard price, or flex price (standard x flex ratio) when `flex` and the model has one."""
        key = self._key(self.prices, model_id, provider)
        if key is None:
            return None
        price = self.prices[key]
        ratio = self.flex_ratios.get(key) if flex else None
        return (price[0] * ratio, price[1] * ratio) if ratio else price

    def audio_price(self, model_id: str, provider: Optional[str], flex: bool = False) -> Optional[float]:
        """Price of the audio input tokens; None = the input price (compute_cost default)."""
        key = self._key(self.prices, model_id, provider)
        if key is None or key not in self.audio_prices:
            return None
        ratio = self.flex_ratios.get(key) if flex else None
        return self.audio_prices[key] * (ratio or 1.0)

    def audio_tokens_per_second(self, model_id: str, provider: Optional[str]) -> float:
        key = self._key(self.prices, model_id, provider)
        return self.audio_rates.get(key, DEFAULT_AUDIO_TOKENS_PER_SECOND) if key else DEFAULT_AUDIO_TOKENS_PER_SECOND


def _positive_number(value: Any, allow_zero: bool = False) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and (value >= 0 if allow_zero else value > 0))


def load_pricing(path: Path = PRICING_PATH) -> Pricing:
    pricing = Pricing(path, {}, [])
    name = path.relative_to(BENCH_DIR).as_posix() if path.is_relative_to(BENCH_DIR) else str(path)
    if not path.is_file():
        pricing.issues.append(Issue("error", f"pricing file not found: {name}"))
        return pricing
    with path.open(encoding="utf-8-sig") as f:
        entries = yaml.safe_load(f) or []
    if not isinstance(entries, list):
        pricing.issues.append(Issue("error", f"{name}: expected a list of {{id, price}}"))
        return pricing
    for index, entry in enumerate(entries, start=1):
        model_id = entry.get("id") if isinstance(entry, dict) else None
        price = parse_price(entry.get("price")) if isinstance(entry, dict) else None
        if not isinstance(model_id, str) or price is None:
            pricing.issues.append(Issue(
                "error", f"{name}: entry {index}: expected {{id, price: [input, output]}}, got {entry!r}"
            ))
            continue
        provider = entry.get("provider")
        key = (model_id, str(provider).lower() if provider else None)
        if key in pricing.prices:
            pricing.issues.append(Issue("error", f"{name}: duplicate price for {model_id!r}"
                                                 f"{f' ({provider})' if provider else ''}"))
        pricing.prices[key] = price
        flex = entry.get("flex")
        if flex is not None:
            if isinstance(flex, bool) or not isinstance(flex, (int, float)) or not 0 < flex <= 1:
                pricing.issues.append(Issue("error", f"{name}: {model_id!r}: flex must be a ratio in ]0, 1], got {flex!r}"))
            else:
                pricing.flex_ratios[key] = float(flex)
        audio_price = entry.get("audio_price")
        if audio_price is not None:
            if _positive_number(audio_price, allow_zero=True):
                pricing.audio_prices[key] = float(audio_price)
            else:
                pricing.issues.append(Issue("error", f"{name}: {model_id!r}: audio_price must be a number >= 0 "
                                                     f"(USD per million audio tokens), got {audio_price!r}"))
        audio_rate = entry.get("audio_tokens_per_second")
        if audio_rate is not None:
            if _positive_number(audio_rate):
                pricing.audio_rates[key] = float(audio_rate)
            else:
                pricing.issues.append(Issue("error", f"{name}: {model_id!r}: audio_tokens_per_second must be "
                                                     f"a positive number, got {audio_rate!r}"))
    return pricing


def setting(config: dict, step: dict, key: str) -> Any:
    """Step value, else campaign default, else built-in default."""
    if key in step:
        return step[key]
    return (config.get("defaults") or {}).get(key, DEFAULTS[key])


def step_task(name: str, step: dict) -> str:
    return step.get("task", name)


def input_source(config: dict, name: str, step: dict) -> Any:
    """Input source of a step. An audio step (transcription) reads the audio file of the lesson:
    `raw`, whatever the campaign default (validate_config rejects another explicit value)."""
    if step_task(name, step) in AUDIO_TASKS:
        return step.get("input_source", "raw")
    return setting(config, step, "input_source")


def function_spec(name: str, step: dict) -> str:
    return step.get("function") or f"steps.{step_task(name, step)}"


def resolve_function(spec: str) -> Callable:
    """`steps.correction` -> bench.steps.correction; other dotted paths are imported as is."""
    module_name, _, attr = spec.rpartition(".")
    if not module_name:
        raise ValueError(f"{spec!r} is not a dotted path (module.function)")
    candidates = [module_name] if module_name.startswith("bench.") else [f"bench.{module_name}", module_name]
    for candidate in candidates:
        try:
            module = importlib.import_module(candidate)
        except ModuleNotFoundError as exc:
            if exc.name and (candidate == exc.name or candidate.startswith(exc.name + ".")):
                continue  # this candidate does not exist, try the next one
            raise
        func = getattr(module, attr, None)
        if not callable(func):
            raise ValueError(f"no function {attr!r} in {candidate}")
        return func
    raise ValueError(f"module {module_name!r} not found")


def step_version(step: dict, func: Callable) -> str:
    if "version" in step:
        return str(step["version"])
    versions = getattr(sys.modules[func.__module__], "VERSIONS", {})
    return str(versions.get(func.__name__, 1))


def previous_step(config: dict, name: str) -> Optional[str]:
    """Input step of a `pipeline` step: `from_step`, else the previous step of the campaign."""
    steps = config.get("steps") or {}
    if steps.get(name, {}).get("from_step"):
        return steps[name]["from_step"]
    names = list(steps)
    index = names.index(name)
    return names[index - 1] if index > 0 else None


def _speaker_issues(speakers: Any, items: list[LessonItem]) -> list[str]:
    """Speaker names of the step param `speakers` or of the lessons' meta.yaml unknown to the app DB."""
    if speakers == "none":
        return []
    try:
        known = {speaker[0] for speaker in _app_speakers()}
    except Exception as exc:  # no app DB: the generation will fail on it, not the check
        return [f"cannot read the speakers of the app DB ({type(exc).__name__}: {exc})"]
    issues = []
    if isinstance(speakers, list):
        issues += [f"speaker {n!r} not in the app DB (known: {sorted(known)})" for n in speakers if n.strip() not in known]
        return issues
    if not known:
        issues.append("no speaker in the app DB: no voice sample will be sent")
    for item in items:
        issues += [f"{item.id}: meta.yaml speaker {n!r} not in the app DB" for n in meta_speakers(item)
                   if n.strip() not in known]
    return issues


def _global_score_issues(config: dict, selected: Optional[list[str]] = None) -> list[Issue]:
    """`global_score` of the steps (step level: must be valid) and of the campaign (must apply to at
    least one step, i.e. one step has all its columns)."""
    from bench import global_score
    from bench.review_app.metrics_table import columns as metric_columns

    issues: list[Issue] = []
    steps = {name: step for name, step in (config.get("steps") or {}).items() if isinstance(step, dict)}
    campaign_problems: dict[str, list[str]] = {}
    applies = []
    for name, step in steps.items():
        columns = metric_columns(step)
        if "global_score" in step:
            if selected and name not in selected:
                continue
            try:
                global_score.parse(step["global_score"], columns)
            except global_score.GlobalScoreError as exc:
                issues += [Issue("error", f"step {name}: global_score: {p}") for p in exc.problems]
        elif config.get("global_score") is not None:
            try:
                global_score.parse(config["global_score"], columns)
                applies.append(name)
            except global_score.GlobalScoreError as exc:
                campaign_problems[name] = exc.problems
    level = "warning" if applies else "error"  # applied nowhere: surely a mistake
    for name, problems in campaign_problems.items():
        if not selected or name in selected:
            issues.append(Issue(level, f"global_score does not apply to step {name}: {'; '.join(problems)}"))
    return issues


def validate_config(config: dict, items: list[LessonItem], selected: Optional[list[str]] = None) -> list[Issue]:
    """Config errors that would make a run fail or be wrong. `selected`: only check these steps."""
    issues: list[Issue] = []

    def error(message: str) -> None:
        issues.append(Issue("error", message))

    def warn(message: str) -> None:
        issues.append(Issue("warning", message))

    def check_route(prefix: str, model_id: Any, provider: Any, report: Callable[[str], None] = error) -> None:
        if not isinstance(model_id, str) or not model_id.strip():
            report(f"{prefix}: model id must be a non-empty string, got {model_id!r}")
        if not isinstance(provider, str) or provider.lower() not in PROVIDERS:
            report(f"{prefix}: 'provider' must be one of {list(PROVIDERS)}, got {provider!r}")

    pricing = load_pricing()
    issues += pricing.issues
    used = {
        alias
        for name, step in (config.get("steps") or {}).items()
        if isinstance(step, dict) and (not selected or name in selected)
        for alias in step.get("models") or []
    }

    models = config.get("models")
    if not isinstance(models, dict) or not models:
        error("'models' must be a mapping alias -> {id, provider, params}")
        models = {}
    for alias, spec in models.items():
        if not isinstance(spec, dict):
            error(f"model {alias!r}: expected a mapping with id/provider/params")
            continue
        check_route(f"model {alias!r}", spec.get("id"), spec.get("provider"))
        if "price" in spec:
            warn(f"model {alias!r}: 'price' is ignored, prices are read from configs/pricing.yaml")
        if isinstance(spec.get("id"), str) and pricing.price(spec["id"], spec.get("provider")) is None:
            # Blocking only for the models that will be called.
            (error if alias in used else warn)(f"model {alias!r}: no price for {spec['id']!r} in configs/pricing.yaml")
        if not isinstance(spec.get("params") or {}, dict):
            error(f"model {alias!r}: 'params' must be a mapping")

    steps = config.get("steps")
    if not isinstance(steps, dict) or not steps:
        error("'steps' must be a non-empty mapping")
        steps = {}
    for name in selected or []:
        if name not in steps:
            error(f"unknown step {name!r} (defined: {', '.join(steps)})")
    needs_ffmpeg = False

    for name, step in steps.items():
        if selected and name not in selected:
            continue
        prefix = f"step {name!r}"
        if not isinstance(step, dict):
            error(f"{prefix}: expected a mapping")
            continue

        task = step_task(name, step)
        kinds = TASK_DATASETS.get(task)
        if kinds is None:
            error(f"{prefix}: unknown task {task!r} (known tasks: {', '.join(TASK_DATASETS)})")
        elif not any(i.kind in kinds for i in items):
            needed = " or ".join(f"dataset.{k}" for k in kinds)
            warn(f"{prefix} needs {' or '.join(repr(k) for k in kinds)} lessons but {needed} is empty")

        spec = function_spec(name, step)
        try:
            resolve_function(spec)
        except (ImportError, ValueError) as exc:
            error(f"{prefix}: function {spec!r} not available ({exc})")

        prompts = step.get("prompts")
        if not isinstance(prompts, list) or not prompts:
            error(f"{prefix}: 'prompts' must be a non-empty list")
        else:
            for prompt in prompts:
                if not (BENCH_DIR / str(prompt)).is_file():
                    error(f"{prefix}: prompt file not found: {prompt}")

        step_models = step.get("models")
        if not isinstance(step_models, list) or not step_models:
            error(f"{prefix}: 'models' must be a non-empty list of model aliases")
        else:
            for alias in step_models:
                if alias not in models:
                    error(f"{prefix}: unknown model alias {alias!r} (defined: {', '.join(models)})")

        source = input_source(config, name, step)
        if source not in INPUT_SOURCES:
            error(f"{prefix}: input_source must be one of {list(INPUT_SOURCES)}, got {source!r}")
        elif task in AUDIO_TASKS and source != "raw":
            error(f"{prefix}: the input of {task!r} is the audio file of the lesson: input_source must be "
                  f"'raw' (or left out), got {source!r}")
        elif source == "pipeline":
            prev = previous_step(config, name)
            if prev is None or prev not in steps:
                error(f"{prefix}: input_source 'pipeline' needs a previous step (or a valid 'from_step')")
            elif (task == "correction" and isinstance(steps[prev], dict)
                  and step_task(prev, steps[prev]) in AUDIO_TASKS):
                error(f"{prefix}: a multimodal transcription is not corrected (skip_correction): "
                      f"'correction' cannot take its input from {prev!r}")

        if task in AUDIO_TASKS:
            for alias in step_models if isinstance(step_models, list) else []:
                provider = (models.get(alias) or {}).get("provider") if isinstance(models.get(alias), dict) else None
                if isinstance(provider, str) and provider.lower() not in AUDIO_PROVIDERS:
                    error(f"{prefix}: model {alias!r}: provider {provider!r} does not accept audio input "
                          f"(use {', '.join(sorted(AUDIO_PROVIDERS))})")
            needs_ffmpeg = True
            speakers = (step.get("params") or {}).get("speakers", SPEAKERS_DEFAULT) \
                if isinstance(step.get("params") or {}, dict) else SPEAKERS_DEFAULT
            problem = check_speakers_param(speakers)
            if problem:
                error(f"{prefix}: params: {problem}")
            else:
                for issue in _speaker_issues(speakers, items):
                    warn(f"{prefix}: params: {issue}")

        if task == "ideas":
            if source == "raw":
                error(f"{prefix}: the ideas are extracted from the edited text: input_source must be 'gold' or 'pipeline'")
            elif source == "pipeline" and prev in steps and step_task(prev, steps[prev] or {}) != "edition":
                error(f"{prefix}: the ideas are extracted from the edited text: the previous step (or 'from_step') "
                      f"must be an edition, got {prev!r}")
            if isinstance(step.get("params") or {}, dict):
                try:
                    load_idea_types(step.get("params") or {})
                except ValueError as exc:
                    error(f"{prefix}: params: {exc}")

        repeats = setting(config, step, "repeats")
        if not isinstance(repeats, int) or repeats < 1:
            error(f"{prefix}: repeats must be an integer >= 1, got {repeats!r}")
        if not isinstance(step.get("params") or {}, dict):
            error(f"{prefix}: 'params' must be a mapping")

        allowed = TASK_METRICS.get(task)
        for metric, options in metric_specs(step, task):
            if allowed is not None and metric not in allowed:
                error(f"{prefix}: metric {metric!r} does not apply to task {task!r} (allowed: {', '.join(allowed)})")
                continue
            try:
                check = getattr(get_metric_module(metric), "check_options", None)
            except KeyError:
                check = None
            for problem in check(options) if check else []:
                error(f"{prefix}: metric {metric}: {problem}")
            baseline = options.get("baseline")
            if baseline and baseline not in models:
                warn(f"{prefix}: metric {metric}: baseline {baseline!r} is not a model alias")
            rubric = options.get("rubric")
            if rubric and not (BENCH_DIR / str(rubric)).is_file():
                warn(f"{prefix}: metric {metric}: rubric file not found: {rubric}")

    issues += _global_score_issues(config, selected)

    if needs_ffmpeg:
        try:
            ffmpeg()
        except AudioError as exc:
            error(f"audio steps need ffmpeg: {exc}")

    max_usd = (config.get("budget") or {}).get("max_usd")
    if max_usd is None:
        warn("budget.max_usd is not set: no cost limit")
    elif not isinstance(max_usd, (int, float)) or max_usd <= 0:
        error(f"budget.max_usd must be a positive number, got {max_usd!r}")
    judge = config.get("judge") or {}
    uses_judge = any(
        metric.startswith("judge_") or is_judge_metric(metric)
        for name, step in steps.items()
        if isinstance(step, dict) and (not selected or name in selected)
        for metric, _ in metric_specs(step)
    )
    if judge or uses_judge:
        # Only blocking when a selected step has a judge metric.
        check_route("judge", judge.get("model"), judge.get("provider"), error if uses_judge else warn)
    calibration = judge.get("calibration_set")
    if calibration and not (BENCH_DIR / str(calibration)).is_file():
        warn(f"judge.calibration_set not found: {calibration}")
    return issues


# --------------------------------------------------------------------------- #
# Planning
# --------------------------------------------------------------------------- #


def gold_input(task: str, item: LessonItem) -> str:
    """Input of a step in `gold` mode: the hand-made output of the previous step of the app.
    Summary and ideas: edited.md (the app reads the edited text)."""
    if task in ("summary", "ideas"):
        return item.edited or ""
    return format_transcript(item.corrected or [])


@dataclass
class Job:
    """One call of a step adapter (lesson x model x prompt x repeat)."""

    step: str
    task: str
    function: str
    func: Callable
    version: str
    item: LessonItem
    model_alias: str
    provider: str
    model_id: str
    params: dict
    price: tuple[float, float]
    prompt_path: str
    prompt: str
    input_source: str
    repeat: int
    timeout: float
    max_retries: int
    input_text: Optional[str] = None  # None until resolved (pipeline input not generated yet)
    # Identity of a non-text input (audio steps: content + span of the audio file), used instead
    # of the hash of input_text, which is then "" (the metrics get no text input).
    input_key: Optional[str] = None
    input_generation_id: Optional[int] = None
    est_tokens_in: int = 0  # text tokens
    est_tokens_out: int = 0
    est_audio_tokens: int = 0  # audio input tokens (audio steps)
    audio_price: Optional[float] = None  # USD per million audio tokens, None = input price
    audio_tokens_per_second: float = DEFAULT_AUDIO_TOKENS_PER_SECOND
    cached_id: Optional[int] = None
    flex: bool = False  # OpenRouter flex tier (--flex); not part of the cache key

    @property
    def call_params(self) -> dict:
        """Params given to the adapter: the campaign params, plus use_flex in flex mode."""
        return {**self.params, "use_flex": True} if self.flex else dict(self.params)

    @property
    def est_cost(self) -> float:
        return compute_cost(self.price, self.est_tokens_in + self.est_audio_tokens, self.est_tokens_out,
                            self.est_audio_tokens, self.audio_price)

    @property
    def input_sha(self) -> str:
        """Identity of the input: the audio key, or the hash of the input text."""
        assert self.input_text is not None, "input not resolved"
        return self.input_key or sha256(self.input_text)

    @property
    def prompt_name(self) -> str:
        return Path(self.prompt_path).stem

    @property
    def cache_key(self) -> str:
        payload = {
            "lesson": self.item.id,
            "step": self.step,
            "function": self.function,
            "version": self.version,
            "provider": self.provider,
            "model": self.model_id,
            "params": {k: v for k, v in self.params.items() if k not in CACHE_NEUTRAL_PARAMS},
            "prompt": sha256(self.prompt),
            "input": self.input_sha,
            "repeat": self.repeat,
        }
        return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False))

    def label(self) -> str:
        return f"{self.step} | {self.item.id} | {self.model_alias} | {self.prompt_name} | r{self.repeat}"


class Planner:
    def __init__(self, config: dict, items: list[LessonItem], db: Optional[BenchDB], flex: bool = False):
        self.config = config
        self.items = items
        self.db = db
        self.flex = flex
        self.pricing = load_pricing()
        self._prompts: dict[str, str] = {}

    def prompt_text(self, path: str) -> str:
        if path not in self._prompts:
            self._prompts[path] = (BENCH_DIR / path).read_text(encoding="utf-8-sig")
        return self._prompts[path]

    def make_job(self, step_name: str, item: LessonItem, alias: str, prompt_path: str, repeat: int) -> Job:
        step = self.config["steps"][step_name]
        model = self.config["models"][alias]
        spec = function_spec(step_name, step)
        func = resolve_function(spec)
        flex = self.flex and self.pricing.flex_available(model["id"], model.get("provider"))
        return Job(
            step=step_name,
            task=step_task(step_name, step),
            function=spec,
            func=func,
            version=step_version(step, func),
            item=item,
            model_alias=alias,
            provider=str(model["provider"]).lower(),
            model_id=model["id"],
            params={**(model.get("params") or {}), **(step.get("params") or {})},
            price=self.pricing.price(model["id"], model.get("provider"), flex=flex),
            audio_price=self.pricing.audio_price(model["id"], model.get("provider"), flex=flex),
            audio_tokens_per_second=self.pricing.audio_tokens_per_second(model["id"], model.get("provider")),
            flex=flex,
            prompt_path=str(prompt_path),
            prompt=self.prompt_text(str(prompt_path)),
            input_source=input_source(self.config, step_name, step),
            repeat=repeat,
            timeout=float(setting(self.config, step, "timeout_s")),
            max_retries=int(setting(self.config, step, "max_retries")),
        )

    def jobs_for_step(self, step_name: str, limit: Optional[int], models: Optional[list[str]]) -> tuple[list[Job], list[str]]:
        step = self.config["steps"][step_name]
        task = step_task(step_name, step)
        kinds = TASK_DATASETS[task]
        lessons = [i for i in self.items if i.kind in kinds][:limit]
        aliases = [a for a in step["models"] if not models or a in models]
        repeats = int(setting(self.config, step, "repeats"))
        jobs, skipped = [], []
        for item in lessons:
            if task in AUDIO_TASKS:
                if item.audio_path is None or item.audio_end is None:
                    skipped.append(f"{step_name} | {item.id}: no audio file")
                    continue
            elif input_source(self.config, step_name, step) == "raw" and item.initial is None:
                skipped.append(f"{step_name} | {item.id}: no initial.md for input_source 'raw'")
                continue
            for prompt_path in step["prompts"]:
                for alias in aliases:
                    for repeat in range(repeats):
                        jobs.append(self.make_job(step_name, item, alias, prompt_path, repeat))
        return jobs, skipped

    def resolve_input(self, job: Job) -> bool:
        """Set job.input_text (and job.input_key). False if it depends on a generation that does not exist yet."""
        if not self._resolve_text(job):
            return False
        if job.task == "ideas" and job.input_key is None:
            job.input_key = ideas_input_key(job.input_text or "", job.params)
        return True

    def _resolve_text(self, job: Job) -> bool:
        """Set job.input_text. False if it depends on a generation that does not exist yet."""
        if job.input_text is not None:
            return True
        if job.task in AUDIO_TASKS:  # input = audio file: identity in input_key, no text input
            job.input_key = audio_input_key(job.item)
            speakers = speakers_input_key(job.item, job.params)  # voice samples sent with the chunks
            if speakers is not None:
                job.input_key += "|" + speakers
            job.input_text = ""
            return True
        if job.input_source == "raw":
            job.input_text = format_transcript(job.item.initial or [])
            return True
        if job.input_source == "gold":
            job.input_text = gold_input(job.task, job.item)
            return True
        # pipeline: output of the previous step, same lesson and model, first prompt, first repeat
        prev_name = previous_step(self.config, job.step)
        prev_prompt = self.config["steps"][prev_name]["prompts"][0]
        prev = self.make_job(prev_name, job.item, job.model_alias, prev_prompt, 0)
        if not self.resolve_input(prev) or self.db is None:
            return False
        row = self.db.cached(prev.cache_key)
        if row is None:
            return False
        job.input_text = row["output"]
        job.input_generation_id = row["id"]
        return True

    def estimate(self, job: Job) -> None:
        """Token estimate of one job. Unresolved pipeline inputs are approximated by the gold input."""
        text = job.input_text if job.input_text is not None else gold_input(job.task, job.item)
        module = sys.modules[job.func.__module__]
        estimator = getattr(module, f"estimate_{job.func.__name__}", None)
        if job.task in AUDIO_TASKS:
            # Audio tokens: seconds of audio used (and of the voice samples sent with every chunk) x
            # the model rate of pricing.yaml.
            seconds = float(job.item.audio_end or 0) + reference_audio_seconds(job.item, job.params)
            job.est_audio_tokens = math.ceil(seconds * job.audio_tokens_per_second)
            if estimator is not None:
                job.est_tokens_in, job.est_tokens_out = estimator(text, job.prompt, job.params, item=job.item)
            return
        if estimator is None:
            from bench.steps import estimate_tokens as estimator
        job.est_tokens_in, job.est_tokens_out = estimator(text, job.prompt, job.params)

    def plan(self, steps: list[str], limit: Optional[int], models: Optional[list[str]]) -> tuple[list[Job], list[str]]:
        all_jobs, all_skipped = [], []
        for step_name in steps:
            jobs, skipped = self.jobs_for_step(step_name, limit, models)
            all_skipped.extend(skipped)
            for job in jobs:
                if self.resolve_input(job) and self.db is not None:
                    row = self.db.cached(job.cache_key)
                    job.cached_id = row["id"] if row else None
                self.estimate(job)
            all_jobs.extend(jobs)
        return all_jobs, all_skipped


def print_flex(requested: bool, flex: dict[str, bool]) -> None:
    """--flex summary: {model label: flex available}."""
    if not requested:
        return
    on = sorted(m for m, available in flex.items() if available)
    off = sorted(m for m, available in flex.items() if not available)
    print(f"--flex: flex tier (price x ratio of configs/pricing.yaml) for {', '.join(on) or 'no model'}"
          + (f"; standard tier for {', '.join(off)} (not OpenRouter or no flex ratio)" if off else ""))
    if on:
        print("Flex calls can be slower and may be refused when capacity is short (retried as errors).")


def print_plan(jobs: list[Job], max_usd: Optional[float], flex: bool = False) -> float:
    """Table of the planned calls per step x model x prompt. Returns the estimated cost to run."""
    groups: dict[tuple, list[Job]] = {}
    for job in jobs:
        groups.setdefault((job.step, job.model_alias + (" (flex)" if job.flex else ""), job.prompt_name), []).append(job)

    w_step = max([len(k[0]) for k in groups] + [4])
    w_model = max([len(k[1]) for k in groups] + [5])
    w_prompt = max([len(k[2]) for k in groups] + [6])
    header = (f"{'step':{w_step}} {'model':{w_model}} {'prompt':{w_prompt}} {'lessons':>7} {'repeats':>7} "
              f"{'calls':>5} {'cached':>6} {'to run':>6} {'est. tokens in/out':>20} {'est. USD':>9}")
    print(header)
    print("-" * len(header))
    total = 0.0
    pending_pipeline = False
    for (step, alias, prompt), group in groups.items():
        todo = [j for j in group if j.cached_id is None]
        cost = sum(j.est_cost for j in todo)
        total += cost
        tokens = (f"{sum(j.est_tokens_in + j.est_audio_tokens for j in todo):,}/"
                  f"{sum(j.est_tokens_out for j in todo):,}")
        n_lessons, n_repeats = len({j.item.id for j in group}), len({j.repeat for j in group})
        mark = ""
        if any(j.input_text is None for j in todo):
            mark, pending_pipeline = " *", True
        print(f"{step:{w_step}} {alias:{w_model}} {prompt:{w_prompt}} {n_lessons:>7} {n_repeats:>7} "
              f"{len(group):>5} {len(group) - len(todo):>6} {len(todo):>6} {tokens:>20} {cost:>9.4f}{mark}")
    print("-" * len(header))
    n_todo = sum(1 for j in jobs if j.cached_id is None)
    budget = f" / budget ${max_usd:.2f}" if max_usd is not None else " (no budget limit)"
    print(f"{len(jobs)} calls, {len(jobs) - n_todo} cached, {n_todo} to run -- estimated cost ${total:.4f}{budget}")
    if pending_pipeline:
        print("* pipeline input not generated yet: estimated from corrected.md")
    print("Estimates use ~3.5 characters/token and do not include reasoning tokens.")
    audio_jobs = [j for j in jobs if j.est_audio_tokens and j.cached_id is None]
    if audio_jobs:
        rates = sorted({f"{j.model_alias} {j.audio_tokens_per_second:g}" for j in audio_jobs})
        print(f"Audio: tokens in include {sum(j.est_audio_tokens for j in audio_jobs):,} audio tokens "
              f"(tokens/s of audio: {', '.join(rates)}; set audio_tokens_per_second / audio_price in "
              "configs/pricing.yaml). OpenRouter reports the actual cost.")
    print_flex(flex, {j.model_alias: j.flex for j in jobs})
    return total


# --------------------------------------------------------------------------- #
# Generation
# --------------------------------------------------------------------------- #


@dataclass
class Outcome:
    result: Optional[dict]
    error: Optional[str]
    attempts: int
    latency_s: float
    tokens_in: int
    tokens_out: int
    cost_usd: float


def execute(job: Job) -> Outcome:
    """Run one job with retries. Runs in a worker thread: no DB access here."""
    tokens_in = tokens_out = audio_tokens_in = 0
    error = None
    attempts = 0
    started = time.perf_counter()

    def cost_of_tokens() -> float:
        return compute_cost(job.price, tokens_in, tokens_out, audio_tokens_in, job.audio_price)

    for attempt in range(job.max_retries + 1):
        attempts += 1
        call_started = time.perf_counter()
        try:
            result = job.func(
                job.input_text, item=job.item, provider=job.provider, model=job.model_id, prompt=job.prompt,
                params=job.call_params, timeout=job.timeout,
            )
            if not isinstance(result, dict) or "output" not in result:
                raise TypeError(f"{job.function} must return a dict with 'output', got {type(result).__name__}")
            tokens_in += int(result.get("tokens_in") or 0)
            tokens_out += int(result.get("tokens_out") or 0)
            audio_tokens_in += int(result.get("audio_tokens_in") or 0)
            # A cost reported by the provider covers this successful attempt only.
            cost = float(result["cost_usd"]) if result.get("cost_usd") is not None else None
            if cost is not None and attempts > 1:
                failed_in = tokens_in - int(result.get("tokens_in") or 0)
                failed_out = tokens_out - int(result.get("tokens_out") or 0)
                failed_audio = audio_tokens_in - int(result.get("audio_tokens_in") or 0)
                cost += compute_cost(job.price, failed_in, failed_out, failed_audio, job.audio_price)
            if cost is None:
                cost = cost_of_tokens()
            return Outcome(result, None, attempts, time.perf_counter() - call_started, tokens_in, tokens_out, cost)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            tokens_in += int(getattr(exc, "tokens_in", 0) or 0)
            tokens_out += int(getattr(exc, "tokens_out", 0) or 0)
            audio_tokens_in += int(getattr(exc, "audio_tokens_in", 0) or 0)
            if not getattr(exc, "retryable", True) or attempt == job.max_retries:
                break
            logger.warning("%s: attempt %d failed (%s), retrying", job.label(), attempts, error)
            time.sleep(RETRY_DELAY_S * 2**attempt)
    return Outcome(None, error, attempts, time.perf_counter() - started, tokens_in, tokens_out, cost_of_tokens())


def generation_record(job: Job, outcome: Outcome) -> dict:
    output = outcome.result["output"] if outcome.result else None
    output_format = None
    if output is not None:
        output_format = "text" if isinstance(output, str) else "json"
        if output_format == "json":
            output = json.dumps(output, ensure_ascii=False)
    return {
        "cache_key": job.cache_key,
        "lesson_id": job.item.id,
        "step": job.step,
        "task": job.task,
        "function": job.function,
        "version": job.version,
        "model_alias": job.model_alias,
        "provider": job.provider,
        "model_id": job.model_id,
        "params": job.call_params,
        "prompt_path": job.prompt_path,
        "prompt_sha": sha256(job.prompt),
        "input_source": job.input_source,
        "input_sha": job.input_sha,
        "input_generation_id": job.input_generation_id,
        "repeat_index": job.repeat,
        "output": output,
        "output_format": output_format,
        "tokens_in": outcome.tokens_in,
        "tokens_out": outcome.tokens_out,
        "cost_usd": outcome.cost_usd,
        "latency_s": round(outcome.latency_s, 3),
        "attempts": outcome.attempts,
        "error": outcome.error,
        "meta": (outcome.result or {}).get("meta"),
    }


def git_commit() -> Optional[str]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=BENCH_DIR, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=BENCH_DIR, capture_output=True, text=True
        ).stdout.strip()
        return commit + ("+dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return None


def confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        print(f"{question} -> no interactive terminal: use --yes to proceed")
        return False
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        print()
        return False


class Runner:
    def __init__(self, db: BenchDB, planner: Planner, run_id: int, max_usd: Optional[float], workers: int):
        self.db = db
        self.planner = planner
        self.run_id = run_id
        self.max_usd = max_usd
        self.workers = workers
        self.spent = 0.0
        self.done = 0
        self.failed = 0
        self.skipped = 0
        self.budget_exceeded = False

    def run_step(self, jobs: list[Job], total: int) -> None:
        ready: list[Job] = []
        for job in jobs:
            if job.input_text is None:  # pipeline input generated earlier in this run
                if not self.planner.resolve_input(job):
                    print(f"  SKIP  {job.label()}: input of the previous step not available")
                    self.skipped += 1
                    continue
                if self.db.cached(job.cache_key):
                    continue
                self.planner.estimate(job)
            ready.append(job)

        queue = iter(ready)
        running: dict[Future, Job] = {}
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            while True:
                while not self.budget_exceeded and len(running) < self.workers:
                    job = next(queue, None)
                    if job is None:
                        break
                    committed = self.spent + sum(j.est_cost for j in running.values())
                    if self.max_usd is not None and committed + job.est_cost > self.max_usd:
                        self.budget_exceeded = True
                        print(f"  STOP  budget: ${committed:.4f} spent or committed, next call estimated "
                              f"${job.est_cost:.4f}, limit ${self.max_usd:.2f}")
                        break
                    running[pool.submit(execute, job)] = job
                if not running:
                    break
                finished, _ = wait(running, return_when=FIRST_COMPLETED)
                for future in finished:
                    self._record(running.pop(future), future.result(), total)

    def _record(self, job: Job, outcome: Outcome, total: int) -> None:
        self.db.save_prompt(sha256(job.prompt), job.prompt_path, job.prompt)
        self.db.add_generation(self.run_id, generation_record(job, outcome))
        self.spent += outcome.cost_usd
        self.done += 1
        status = "ok    " if outcome.error is None else "FAILED"
        line = (f"  [{self.done}/{total}] {status} {job.label()}  {outcome.latency_s:.1f}s  "
                f"${outcome.cost_usd:.4f}  ({outcome.tokens_in:,}/{outcome.tokens_out:,} tok)")
        if outcome.attempts > 1:
            line += f"  {outcome.attempts} attempts"
        print(line)
        if outcome.error:
            self.failed += 1
            print(f"         {outcome.error}")


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #


def print_issues(title: str, issues: list[Issue]) -> None:
    if issues:
        print(f"\n{title}:")
        for issue in issues:
            print(f"    {issue.format()}")


def step_tasks(config: dict, names: Optional[list[str]] = None) -> Optional[set[str]]:
    """Tasks of the steps `names` (default: all the steps of the campaign); None if the steps are invalid."""
    steps = config.get("steps")
    if not isinstance(steps, dict) or not all(isinstance(s, dict) for s in steps.values()):
        return None
    return {step_task(n, steps[n]) for n in (names or steps) if n in steps}


def check(config_path: Path) -> int:
    config = load_config(config_path)
    campaign = (config.get("campaign") or {}).get("name", config_path.stem)
    print(f"Campaign: {campaign}  (dataset {config.get('dataset_version', '?')})")
    print(f"Config:   {config_path}\n")

    tasks = step_tasks(config)
    items, dataset_issues = load_dataset(config, tasks)
    for item in items:
        if needs_audio(item.kind, tasks):
            validate_audio(item)  # ffmpeg: readable, long enough for corrected.md
    width = max((len(i.id) for i in items), default=0)
    for item in items:
        if item.n_errors:
            status = f"{item.n_errors} error(s)"
        elif item.n_warnings:
            status = "OK with warnings"
        else:
            status = "OK"
        print(f"[{item.kind:8}] {item.id:{width}}  {status:18} {describe(item)}")
        for issue in item.issues:
            print(f"    {issue.format()}")

    config_issues = validate_config(config, items)
    print_issues("Dataset", dataset_issues)
    print_issues("Campaign", config_issues)

    all_issues = dataset_issues + config_issues + [i for item in items for i in item.issues]
    n_errors = sum(1 for i in all_issues if i.level == "error")
    n_warnings = len(all_issues) - n_errors
    n_bad = sum(1 for i in items if i.n_errors)
    print(f"\n{len(items)} lesson(s), {n_bad} with errors -- {n_errors} error(s), {n_warnings} warning(s)")
    return 1 if n_errors else 0


def _split(values: Optional[list[str]]) -> Optional[list[str]]:
    """`--steps a,b c` -> [a, b, c]"""
    if not values:
        return None
    return [v for value in values for v in value.split(",") if v]


@dataclass
class Campaign:
    path: Path
    config: dict
    name: str
    items: list[LessonItem]
    steps: list[str]  # selected steps, in campaign order
    models: Optional[list[str]]  # selected model aliases, None = all
    db_path: Path
    judge_confirmed: bool = False  # judge cost already accepted with the generation


def run_campaign(config_path: Path, args: argparse.Namespace) -> int:
    """generate -> score (or a single phase with --only); results in the review app."""
    config = load_config(config_path)
    name = (config.get("campaign") or {}).get("name", config_path.stem)
    all_steps = list(config.get("steps") or {})
    steps = _split(args.steps) or all_steps
    models = _split(args.models)

    items, dataset_issues = load_dataset(config, step_tasks(config, steps))
    issues = dataset_issues + validate_config(config, items, steps)
    issues += [i for item in items for i in item.issues if i.level == "error"]
    for alias in models or []:
        if alias not in (config.get("models") or {}):
            issues.append(Issue("error", f"unknown model alias {alias!r} in --models"))
    errors = [i for i in issues if i.level == "error"]
    if errors:
        print_issues("Cannot run, fix these errors first (details with --check)", errors)
        return 1

    campaign = Campaign(
        path=config_path,
        config=config,
        name=name,
        items=items,
        steps=[s for s in all_steps if s in steps],  # campaign order (pipeline inputs come first)
        models=models,
        db_path=BENCH_DIR / config.get("output_db", "results/bench.sqlite"),
    )
    print(f"Campaign: {name}  (dataset {config.get('dataset_version', '?')})")
    print(f"Steps: {', '.join(campaign.steps)}  |  models: {', '.join(models) if models else 'all'}"
          f"{f'  |  limit: {args.limit} lesson(s)' if args.limit else ''}")
    print(f"Database: {campaign.db_path}\n")

    code = 0
    if args.only in (None, "generate"):
        code, proceed = generate(campaign, args)
        if not proceed or args.only == "generate":
            return code
    if not campaign.db_path.is_file():
        print("No generation yet: nothing to score.")
        return 1

    db = BenchDB(campaign.db_path)
    try:
        jobs, _ = Planner(config, items, db).plan(campaign.steps, args.limit, models)
        print()
        score_jobs(config, jobs, db).print()
        code = max(code, score_judge(campaign, args, jobs, db))
    finally:
        db.close()
    print(f"\nResults: python -m bench.review_app  (campaign {campaign.path.stem})")
    return code


def uses_judge(config: dict, steps: list[str]) -> bool:
    return any(is_judge_metric(metric) for step in steps for metric, _ in metric_specs(config["steps"][step]))


def judge_model(config: dict, args: argparse.Namespace) -> JudgeModel:
    defaults = {**DEFAULTS, **(config.get("defaults") or {})}
    # Judge calls read a whole lesson (and may reason): at least 10 minutes unless judge.timeout_s.
    return JudgeModel.from_config(config, load_pricing(), flex=args.flex, timeout=max(600.0, float(defaults["timeout_s"])),
                                  max_retries=int(defaults["max_retries"]))


def score_judge(campaign: Campaign, args: argparse.Namespace, jobs: list[Job], db: BenchDB) -> int:
    """Judge metrics of the generated outputs: estimate, confirmation, calls. Returns an exit code."""
    config = campaign.config
    if not uses_judge(config, campaign.steps):
        return 0
    judge = judge_model(config, args)
    tasks = plan_judge(config, jobs, db, judge, metric_specs, reference_text, gold_input)
    summary = JudgeSummary()
    rescore_judged(tasks, db, judge, summary)
    tasks = calls_needed(tasks)
    if not tasks:
        summary.print()
        print("Judge: every judgment is cached.")
        return 1 if summary.errors else 0
    budget = config.get("budget") or {}
    max_usd = budget.get("max_usd")
    estimated = print_judge_plan(tasks, judge)
    if max_usd is not None and estimated > max_usd:
        print(f"\nEstimated judge cost ${estimated:.4f} exceeds budget.max_usd ${max_usd:.2f}.")
        return 1
    if args.dry_run:
        return 0
    if (budget.get("dry_run_estimate", True) and not args.yes and not campaign.judge_confirmed
            and not confirm(f"\nRun {len(tasks)} judge scores?")):
        print("Judge skipped.")
        return 1
    workers = args.workers or int((config.get("defaults") or {}).get("workers", DEFAULTS["workers"]))
    print()
    run_judge(tasks, db, judge, workers=workers, max_usd=max_usd, summary=summary)
    summary.print()
    return 1 if summary.failed or summary.errors else 0


def generate(campaign: Campaign, args: argparse.Namespace) -> tuple[int, bool]:
    """Generation phase. Returns (exit code, whether scoring should follow)."""
    config, items, steps, models, db_path = (
        campaign.config, campaign.items, campaign.steps, campaign.models, campaign.db_path
    )
    budget = config.get("budget") or {}
    max_usd = budget.get("max_usd")

    read_db = BenchDB.open_existing(db_path)
    judge_tasks = []
    try:
        jobs, skipped = Planner(config, items, read_db, flex=args.flex).plan(steps, args.limit, models)
        if args.only is None and uses_judge(config, steps):
            judge_tasks = calls_needed(plan_judge(config, jobs, read_db, judge_model(config, args), metric_specs,
                                                  reference_text, gold_input, include_pending=True))
    finally:
        if read_db:
            read_db.close()
    for message in skipped:
        print(f"SKIP  {message}")
    generation_cost = print_plan(jobs, max_usd, flex=args.flex)
    judge_cost = print_judge_plan(judge_tasks, judge_model(config, args)) if judge_tasks else 0.0
    estimated = generation_cost + judge_cost
    if judge_tasks:
        print(f"\nTotal estimated cost ${estimated:.4f} (generation ${generation_cost:.4f} + judge ${judge_cost:.4f})")

    todo = [j for j in jobs if j.cached_id is None]
    if max_usd is not None and estimated > max_usd:
        print(f"\nEstimated cost ${estimated:.4f} exceeds budget.max_usd ${max_usd:.2f}: "
              "reduce the campaign (--limit, --steps, --models) or raise the budget.")
        return 1, False
    if args.dry_run:
        return 0, False
    if not todo:
        print("\nNothing to generate: every call is cached.")
        return 0, True
    question = f"\nRun {len(todo)} calls" + (f" and {len(judge_tasks)} judge scores" if judge_tasks else "") + "?"
    if budget.get("dry_run_estimate", True) and not args.yes and not confirm(question):
        print("Aborted.")
        return 1, False
    campaign.judge_confirmed = True

    db = BenchDB(db_path)
    planner = Planner(config, items, db, flex=args.flex)
    run_id = db.start_run(
        campaign=campaign.name,
        config_path=str(campaign.path),
        config_hash=sha256(campaign.path.read_text(encoding="utf-8-sig")),
        dataset_version=config.get("dataset_version"),
        git_commit=git_commit(),
        args={k: v for k, v in vars(args).items() if k != "config"},
        estimated_usd=estimated,
    )
    workers = args.workers or int((config.get("defaults") or {}).get("workers", DEFAULTS["workers"]))
    runner = Runner(db, planner, run_id, max_usd, workers)
    print(f"\nRun #{run_id}")
    status = "failed"
    try:
        for step in steps:
            step_jobs = [j for j in todo if j.step == step]
            if step_jobs:
                print(f"\n== {step} ({len(step_jobs)} calls)")
                runner.run_step(step_jobs, len(todo))
            if runner.budget_exceeded:
                break
        status = "budget_exceeded" if runner.budget_exceeded else "completed"
    except KeyboardInterrupt:
        status = "interrupted"
        print("\nInterrupted: finished calls are saved, the next launch resumes from the cache.")
    finally:
        db.finish_run(run_id, status, runner.spent)
        db.close()

    print(f"\nRun #{run_id} {status}: {runner.done - runner.failed} generated, {runner.failed} failed, "
          f"{runner.skipped} skipped -- cost ${runner.spent:.4f} (estimated ${estimated:.4f})")
    if runner.failed:
        print("Failed calls are retried at the next launch.")
    return (0 if status == "completed" and not runner.failed else 1), status != "interrupted"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench.run", description="Run a bench campaign.")
    parser.add_argument("config", type=Path, help="campaign YAML file (e.g. bench/configs/campaign.yaml)")
    parser.add_argument("--check", action="store_true", help="validate the config and the dataset, then exit")
    parser.add_argument("--dry-run", action="store_true", help="show the calls to run and their estimated cost")
    parser.add_argument("--limit", type=int, help="number of lessons per dataset (quick test)")
    parser.add_argument("--steps", nargs="+", help="subset of steps")
    parser.add_argument("--models", nargs="+", help="subset of model aliases")
    parser.add_argument("--only", choices=["generate", "score"], help="run a single phase")
    parser.add_argument("--workers", type=int, help="parallel calls (default: defaults.workers or 1)")
    parser.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation")
    parser.add_argument("--flex", action="store_true",
                        help="OpenRouter flex tier for the models with a flex ratio in configs/pricing.yaml")
    parser.add_argument("--verbose", "-v", action="store_true", help="show the logs of the app code")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if not args.verbose:
        # The app logs every LLM error / ignored line; the bench records them in the generations.
        logging.getLogger("app.services").setLevel(logging.CRITICAL)

    if not args.config.is_file():
        parser.error(f"config file not found: {args.config}")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be >= 1")
    if args.check:
        return check(args.config)
    return run_campaign(args.config, args)


if __name__ == "__main__":
    sys.exit(main())
