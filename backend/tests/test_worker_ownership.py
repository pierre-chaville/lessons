"""Tests of the tasks shared by several workers: claim, heartbeat, crash and shutdown."""

import threading
import time
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app import crud
from app.models import Lesson, Task
from app.tasks import worker


@pytest.fixture
def engine(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    # A file: the threads of the worker each need their own connection.
    engine = create_engine(f"sqlite:///{tmp_path}/tasks.db", connect_args={"timeout": 10})
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(worker, "engine", engine)
    monkeypatch.setattr(worker, "should_stop", False)
    yield engine
    engine.dispose()


def _add_task(engine: Engine, **fields) -> int:
    with Session(engine) as session:
        lesson = Lesson(title="Lesson", filename="a.mp3", process_status="summary")
        session.add(lesson)
        session.commit()
        task = Task(**{"task_type": "summary", "parameters": {"lesson_id": lesson.id}, **fields})
        session.add(task)
        session.commit()
        return task.id


def _state(engine: Engine, task_id: int) -> tuple[Task, str | None]:
    with Session(engine) as session:
        task = session.get(Task, task_id)
        return task, session.get(Lesson, task.parameters["lesson_id"]).process_status


def test_only_one_worker_gets_a_task(engine: Engine) -> None:
    task_id = _add_task(engine)
    with Session(engine) as first, Session(engine) as second:
        # Both workers read the task while it is pending.
        first_view, second_view = first.get(Task, task_id), second.get(Task, task_id)
        first.commit()
        second.commit()
        assert crud.claim_task(first, first_view, "worker-1")
        assert not crud.claim_task(second, second_view, "worker-2")
    task, _status = _state(engine, task_id)
    assert (task.status, task.worker_id) == ("running", "worker-1")
    assert task.start_date and task.heartbeat_at


def test_a_task_taken_by_another_worker_is_not_processed(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    _add_task(engine)
    processed = []

    def lose_the_claim(*_args) -> bool:
        worker.should_stop = True
        return False

    monkeypatch.setattr(worker.crud, "claim_task", lose_the_claim)
    monkeypatch.setattr(worker, "process_task", lambda _session, task: processed.append(task.id))
    worker.task_worker_loop("lesson", "lesson")
    assert processed == []


def test_a_heartbeat_only_confirms_the_running_tasks_of_its_worker(engine: Engine) -> None:
    old = datetime.utcnow() - timedelta(hours=1)
    mine = _add_task(engine, status="running", worker_id="worker-1", heartbeat_at=old)
    done = _add_task(engine, status="completed", worker_id="worker-1", heartbeat_at=old)
    other = _add_task(engine, status="running", worker_id="worker-2", heartbeat_at=old)
    with Session(engine) as session:
        crud.record_heartbeat(session, "worker-1")
    assert _state(engine, mine)[0].heartbeat_at > old
    assert _state(engine, done)[0].heartbeat_at == old
    assert _state(engine, other)[0].heartbeat_at == old


def test_only_the_tasks_of_dead_workers_are_failed(engine: Engine) -> None:
    now, old = datetime.utcnow(), datetime.utcnow() - timedelta(seconds=worker.ABANDONED_TASK_SECONDS + 5)
    alive = _add_task(engine, status="running", worker_id="other", start_date=old, heartbeat_at=now)
    dead = _add_task(engine, status="running", worker_id="crashed", start_date=old, heartbeat_at=old)
    # Started by the version before the heartbeats.
    former = _add_task(engine, status="running", start_date=old)
    waiting = _add_task(engine, created_at=old)
    with Session(engine) as session:
        worker.fail_abandoned_tasks(session)

    assert _state(engine, alive)[0].status == "running"
    assert _state(engine, alive)[1] == "summary"
    assert _state(engine, waiting)[0].status == "pending"
    for task_id in (dead, former):
        task, process_status = _state(engine, task_id)
        assert (task.status, process_status) == ("failed", None)
        assert "stopped unexpectedly" in task.error


def test_requeue_releases_the_lesson_and_ignores_finished_tasks(engine: Engine) -> None:
    running = _add_task(engine, status="running", worker_id="worker-1", start_date=datetime.utcnow())
    done = _add_task(engine, status="completed", worker_id="worker-1")
    other = _add_task(engine, status="running", worker_id="worker-2")
    with Session(engine) as session:
        assert [task.id for task in crud.requeue_running_tasks(session, "worker-1")] == [running]
    task, process_status = _state(engine, running)
    assert (task.status, task.worker_id, task.start_date, process_status) == ("pending", None, None, None)
    assert _state(engine, done)[0].status == "completed"
    assert _state(engine, other)[0].status == "running"


@pytest.mark.parametrize(("task_seconds", "finished", "status"), [(1.5, True, "completed"), (30, False, "pending")])
def test_shutdown_waits_for_the_task_then_requeues_it(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, task_seconds: float, finished: bool, status: str
) -> None:
    task_id = _add_task(engine)
    release = threading.Event()

    def slow_task(session: Session, task: Task) -> None:
        worker.should_stop = True
        if not release.wait(task_seconds):
            worker.update_task_status(session, task, "completed")

    monkeypatch.setattr(worker, "process_task", slow_task)
    monkeypatch.setattr(worker, "check_schema_version", lambda: True)
    monkeypatch.setattr(worker, "heartbeat_loop", lambda: None)
    monkeypatch.setattr(worker, "rag_embedding_refresh_loop", lambda: None)
    monkeypatch.setattr(worker, "TASK_POLL_SLEEP_SECONDS", 0.05)
    monkeypatch.setattr(worker, "SHUTDOWN_GRACE_SECONDS", 4 if finished else 0.5)
    started = time.monotonic()
    try:
        assert worker.worker_loop() is finished
        assert _state(engine, task_id)[0].status == status
        assert time.monotonic() - started < 10
    finally:
        release.set()
