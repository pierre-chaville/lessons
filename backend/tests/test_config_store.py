"""Tests for loading the configuration from the database, and for the startup of the application."""

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import main
from app.config import CONFIG_RECORD_ID, DEFAULT_CONFIG, load_config, normalize_config, store
from app.models import AppConfig

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(store, "engine", engine)
    monkeypatch.setattr(store, "create_db_and_tables", lambda: None)
    monkeypatch.setattr(store, "CONFIG_FILE", tmp_path / "config.yaml")
    return engine


def _saved(engine) -> dict | None:
    with Session(engine) as session:
        record = session.get(AppConfig, CONFIG_RECORD_ID)
        return record.data if record else None


def test_empty_database_is_seeded_from_the_file(engine) -> None:
    store.CONFIG_FILE.write_text("transcribe:\n  language: en\n", encoding="utf-8")
    config = load_config()
    assert config["transcribe"]["language"] == "en"
    assert _saved(engine) == config


def test_legacy_configuration_is_migrated_and_saved(engine) -> None:
    legacy = {"api_key": "secret", "summary": {"prompt": "Résume", "max_length": 100, "brief": {"prompt": "Bref"}}}
    with Session(engine) as session:
        session.add(AppConfig(id=CONFIG_RECORD_ID, data=legacy))
        session.commit()
    config = load_config()
    assert config["summary"]["prompts"][0]["text"] == "Résume"
    assert config["summary"]["prompts"][0]["max_tokens"] == 400
    assert config["brief"]["prompt"] == "Bref"
    assert "api_key" not in config
    assert _saved(engine) == config == normalize_config(legacy)


def test_defaults_are_returned_and_protected_when_the_database_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> None:
        raise RuntimeError("no database")

    monkeypatch.setattr(store, "create_db_and_tables", fail)
    config = load_config()
    assert config == DEFAULT_CONFIG
    config["transcribe"]["language"] = "xx"
    assert DEFAULT_CONFIG["transcribe"]["language"] == "fr"


def test_api_updates_the_schema_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(main, "run_startup_migrations", lambda: calls.append(1))
    with TestClient(main.app):
        assert calls == [1]


def test_importing_the_package_loads_the_env_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("LESSONS_TEST_VARIABLE=from-file\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", "import os, app; print(os.environ['LESSONS_TEST_VARIABLE'])"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(BACKEND_DIR)},
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "from-file", result.stderr
