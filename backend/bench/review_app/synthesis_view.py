"""Faithfulness of the multi-document syntheses, read from the files written by `bench.synthesis`."""

from __future__ import annotations

import json
from pathlib import Path

from bench.dataset import BENCH_DIR
from bench.review_app.data import NotFound

VIEWS_DIR = BENCH_DIR / "results" / "synthesis" / "views"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def syntheses_list() -> list[dict]:
    """Summary of each checked synthesis, most recently checked first."""
    summaries = [_load(path)["summary"] for path in VIEWS_DIR.glob("*.json")]
    return sorted(summaries, key=lambda summary: summary["updated_at"], reverse=True)


def synthesis_detail(name: str) -> dict:
    # The name is compared with the existing files, never used to build a path.
    path = next((path for path in VIEWS_DIR.glob("*.json") if path.stem == name), None)
    if path is None:
        raise NotFound(f"unknown synthesis {name!r}")
    return _load(path)
