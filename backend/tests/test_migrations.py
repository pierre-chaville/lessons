"""Tests of the Alembic migrations that do not need PostgreSQL. CI also runs them on PostgreSQL."""

import importlib.util
from datetime import datetime
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core import database
from app.core.settings import BACKEND_DIR
from app.models import Lesson

ALEMBIC_DIR = BACKEND_DIR / "alembic"


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    monkeypatch.setattr(database, "engine", engine)
    return engine


def _revision(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ALEMBIC_DIR / "versions" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("value", "driver"),
    [
        ("postgresql://user:p%40ss@host:5432/lessons?sslmode=require", "postgresql+psycopg2"),
        ("postgresql+psycopg2://user:p%40ss@host/lessons", "postgresql+psycopg2"),
        ("sqlite://", "sqlite"),
    ],
)
def test_postgresql_urls_use_the_installed_driver(value: str, driver: str) -> None:
    url = database.database_url(value)
    assert url.drivername == driver
    if driver != "sqlite":
        assert url.password == "p@ss"
        assert create_engine(url).dialect.driver == "psycopg2"


def test_migrations_have_one_head() -> None:
    assert len(ScriptDirectory(str(ALEMBIC_DIR)).get_heads()) == 1


def test_baseline_accepts_the_tables_of_the_models(engine) -> None:
    baseline = _revision("20261230_01_baseline")
    SQLModel.metadata.create_all(engine)
    with engine.connect() as connection:
        assert baseline.missing_columns(connection) == []


def test_baseline_refuses_an_older_database(engine) -> None:
    baseline = _revision("20261230_01_baseline")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE course (id INTEGER PRIMARY KEY, name VARCHAR, description VARCHAR)"))
        with Operations.context(MigrationContext.configure(connection)):
            with pytest.raises(RuntimeError, match="course.parent_id, course.sort_order"):
                baseline.upgrade()


def test_blank_hebrew_years_are_filled(engine) -> None:
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        for title, year in (("none", None), ("blank", " "), ("kept", "5700")):
            session.add(Lesson(title=title, filename="a.mp3", date=datetime(2026, 1, 1), hebrew_year=year))
        session.commit()
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            _revision("20261230_03_fill_hebrew_year").upgrade()
        rows = connection.execute(text("SELECT title, hebrew_year FROM lesson")).all()
    assert dict(rows) == {"none": "5786", "blank": "5786", "kept": "5700"}


def test_schema_version_is_checked_without_changing_the_database(engine, caplog: pytest.LogCaptureFixture) -> None:
    assert database.check_schema_version() is False
    assert "alembic upgrade head" in caplog.text
    with engine.begin() as connection:
        assert connection.execute(text("SELECT count(*) FROM sqlite_master")).scalar() == 0
        MigrationContext.configure(connection).stamp(ScriptDirectory(str(ALEMBIC_DIR)), "head")
    assert database.check_schema_version() is True


def test_unreachable_database_does_not_stop_the_startup(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(database, "engine", create_engine(f"sqlite:///{tmp_path}/missing/folder.db"))
    assert database.check_schema_version() is False
