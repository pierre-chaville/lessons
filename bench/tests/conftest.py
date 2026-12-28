import sys
from pathlib import Path

# Make `bench` importable when pytest is run from anywhere; importing it adds `backend/` to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import bench  # noqa: E402, F401


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_app_speakers(monkeypatch):
    """Tests never read the speakers of the app DB: none by default (set `no_app_speakers.value` to add some)."""
    from bench import run, steps

    holder = type("Speakers", (), {"value": ()})()
    monkeypatch.setattr(steps, "_app_speakers", lambda: holder.value)
    monkeypatch.setattr(run, "_app_speakers", lambda: holder.value)
    return holder
