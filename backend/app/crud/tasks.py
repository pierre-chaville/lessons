"""Database access for background tasks."""

from datetime import datetime
from typing import List, Optional

from sqlalchemy import String, cast, func, update
from sqlmodel import Session, select

from app.models import Lesson, LessonEditor, Task
from app.utils.dates import utc_now


def get_active_task_of_type(session: Session, task_type: str) -> Optional[Task]:
    """A pending or running task of the given type, if any."""
    statement = (
        select(Task)
        .where(Task.task_type == task_type, Task.status.in_(("pending", "running")))
        .order_by(Task.created_at)
    )
    return session.exec(statement).first()


def get_latest_task_of_type(session: Session, task_type: str) -> Optional[Task]:
    """Most recently created task of the given type, whatever its status."""
    statement = (
        select(Task)
        .where(Task.task_type == task_type)
        .order_by(Task.created_at.desc(), Task.id.desc())
    )
    return session.exec(statement).first()


def create_task(
    session: Session,
    task_type: str,
    parameters: Optional[dict] = None,
    status: str = "pending",
    created_by_id: Optional[str] = None,
) -> Task:
    """Create a new task"""
    task = Task(
        task_type=task_type,
        status=status,
        parameters=parameters,
        created_by_id=created_by_id,
        created_at=utc_now(),
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def get_task(session: Session, task_id: int) -> Optional[Task]:
    """Get task by ID"""
    return session.get(Task, task_id)


def get_all_tasks(session: Session) -> List[Task]:
    """Get all tasks"""
    statement = select(Task).order_by(Task.created_at.desc())
    return list(session.exec(statement).all())


def get_tasks_for_editor(session: Session, user_id: str) -> List[Task]:
    """Get the tasks on the lessons the user is assigned to as editor."""
    assigned_lesson_ids = select(cast(LessonEditor.lesson_id, String)).where(LessonEditor.user_id == user_id)
    # Compared as text: casting to integer would fail on PostgreSQL if one task had an invalid lesson_id.
    task_lesson_id = cast(Task.parameters["lesson_id"].as_string(), String)
    statement = select(Task).where(task_lesson_id.in_(assigned_lesson_ids)).order_by(Task.created_at.desc())
    return list(session.exec(statement).all())


def claim_task(session: Session, task: Task, worker_id: str) -> bool:
    """Give a pending task to a worker. False if another worker took it first."""
    now = utc_now()
    result = session.exec(
        update(Task)
        .where(Task.id == task.id, Task.status == "pending")
        .values(status="running", worker_id=worker_id, start_date=now, heartbeat_at=now)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    if result.rowcount != 1:
        return False
    session.refresh(task)
    return True


def record_heartbeat(session: Session, worker_id: str) -> None:
    """Confirm that the worker still runs its tasks."""
    session.exec(
        update(Task)
        .where(Task.worker_id == worker_id, Task.status == "running")
        .values(heartbeat_at=utc_now())
        .execution_options(synchronize_session=False)
    )
    session.commit()


def get_abandoned_tasks(session: Session, silent_since: datetime) -> list[Task]:
    """Running tasks whose worker has given no sign of life since the given date."""
    last_sign = func.coalesce(Task.heartbeat_at, Task.start_date, Task.created_at)
    statement = select(Task).where(Task.status == "running", last_sign < silent_since).order_by(Task.created_at)
    return list(session.exec(statement).all())


def requeue_running_tasks(session: Session, worker_id: str) -> list[Task]:
    """Put the unfinished tasks of a worker back in the queue, and return them. Their lessons are released."""
    tasks = session.exec(select(Task).where(Task.worker_id == worker_id, Task.status == "running")).all()
    requeued = []
    for task in tasks:
        # The status is checked again: the task may have finished in the meantime.
        result = session.exec(
            update(Task)
            .where(Task.id == task.id, Task.worker_id == worker_id, Task.status == "running")
            .values(status="pending", worker_id=None, start_date=None, heartbeat_at=None)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            continue
        requeued.append(task)
        lesson_id = (task.parameters or {}).get("lesson_id")
        lesson = session.get(Lesson, lesson_id) if lesson_id else None
        if lesson:
            lesson.process_status = None
            session.add(lesson)
    # One transaction: the next worker must not take a task before its lesson is released.
    session.commit()
    return requeued


def delete_task(session: Session, task_id: int) -> bool:
    """Delete a task"""
    task = session.get(Task, task_id)
    if task:
        session.delete(task)
        session.commit()
        return True
    return False
