"""Editors: tasks limited to their assigned lessons, no access to the configuration."""

from typing import Iterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import crud
from app.config import DEFAULT_CONFIG
from app.core import auth, database
from app.core.error_handlers import register_error_handlers
from app.models import Booklet, BookletItem, Lesson, Task
from app.routers import booklets, config, tasks


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def lesson_ids(session: Session) -> list[int]:
    """Two lessons; "ed" is assigned to the first one only."""
    rows = [Lesson(title=title, filename=f"{title}.mp3") for title in ("mine", "other")]
    session.add_all(rows)
    session.commit()
    ids = [row.id for row in rows]
    crud.set_lesson_editors(session, ids[0], ["ed"])
    crud.set_lesson_editors(session, ids[1], ["someone_else"])
    return ids


def _client(session: Session, role: str) -> httpx.AsyncClient:
    app = FastAPI()
    register_error_handlers(app)
    for module in (tasks, config, booklets):
        app.include_router(module.router)
    app.dependency_overrides[auth.require_auth] = lambda: {"sub": "ed", "role": role}
    app.dependency_overrides[database.get_session] = lambda: session
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def task_ids(session: Session, lesson_ids: list[int]) -> dict[str, int]:
    parameters = {
        "mine": {"lesson_id": lesson_ids[0]},
        "mine_as_text": {"lesson_id": str(lesson_ids[0])},
        "other": {"lesson_id": lesson_ids[1]},
        "invalid": {"lesson_id": "abc"},
        "no_lesson": {"booklet_id": 1},
        "no_parameters": None,
    }
    return {name: crud.create_task(session, "summary", value).id for name, value in parameters.items()}


@pytest.mark.anyio
async def test_editors_only_read_the_tasks_of_their_lessons(session, task_ids) -> None:
    readable = {"mine", "mine_as_text"}
    async with _client(session, "editor") as client:
        listed = (await client.get("/tasks")).json()
        statuses = {name: (await client.get(f"/tasks/{task_id}")).status_code for name, task_id in task_ids.items()}
        missing = await client.get("/tasks/9999")

    assert {task["id"] for task in listed} == {task_ids[name] for name in readable}
    assert statuses == {name: 200 if name in readable else 403 for name in task_ids}
    assert missing.status_code == 404


@pytest.mark.anyio
@pytest.mark.parametrize("role", ["publisher", "admin"])
async def test_publishers_and_admins_read_every_task(session, task_ids, role: str) -> None:
    async with _client(session, role) as client:
        assert {task["id"] for task in (await client.get("/tasks")).json()} == set(task_ids.values())
        assert (await client.get(f"/tasks/{task_ids['no_lesson']}")).status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize("parameters", [None, {}, {"lesson_id": None}, {"lesson_id": 0}, {"lesson_id": "abc"}])
async def test_editors_cannot_create_a_task_without_a_lesson(session, lesson_ids, parameters) -> None:
    body = {"task_type": "summary", "parameters": parameters}
    async with _client(session, "editor") as client:
        assert (await client.post("/tasks", json=body)).status_code == 403
    assert session.exec(select(Task)).all() == []


@pytest.mark.anyio
async def test_editors_create_tasks_on_their_lessons_only(session, lesson_ids) -> None:
    async with _client(session, "editor") as client:
        statuses = [
            (await client.post("/tasks", json={"task_type": "summary", "parameters": {"lesson_id": i}})).status_code
            for i in lesson_ids
        ]
    assert statuses == [200, 403]


@pytest.mark.anyio
async def test_booklet_launch_ignores_a_lesson_sent_in_the_parameters(session, lesson_ids) -> None:
    booklet = Booklet(title="B")
    session.add(booklet)
    session.commit()
    session.add(BookletItem(booklet_id=booklet.id, position=1, item_type="lesson", lesson_id=lesson_ids[0]))
    session.commit()
    body = {
        "task_types": ["summary"],
        "task_parameters_by_type": {"summary": {"lesson_id": lesson_ids[1], "prompt_type": "A"}},
    }
    async with _client(session, "editor") as client:
        assert (await client.post(f"/booklets/{booklet.id}/tasks", json=body)).status_code == 201

    task = session.exec(select(Task)).one()
    assert (task.parameters["lesson_id"], task.parameters["prompt_type"]) == (lesson_ids[0], "A")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("role", "config_status", "prompts_status"),
    [("reader", 403, 403), ("editor", 403, 200), ("publisher", 200, 200), ("admin", 200, 200)],
)
async def test_configuration_and_prompt_names(session, monkeypatch, role, config_status, prompts_status) -> None:
    monkeypatch.setattr(config.config_module, "load_config", lambda: DEFAULT_CONFIG)
    monkeypatch.setattr(config.config_module, "get_config_value", lambda _key: "value")
    async with _client(session, role) as client:
        assert (await client.get("/config")).status_code == config_status
        assert (await client.get("/config/summary.prompts")).status_code == config_status
        response = await client.get("/tasks/prompts")

    assert response.status_code == prompts_status
    if prompts_status == 200:
        steps = ("transcribe", "correction", "edition", "extraction", "sources", "summary", "ideas")
        assert response.json() == {step: [p["name"] for p in DEFAULT_CONFIG[step]["prompts"]] for step in steps}
