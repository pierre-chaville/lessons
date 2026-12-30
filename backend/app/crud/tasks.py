"""Database access for background tasks."""

from datetime import datetime
from typing import List, Optional

from sqlalchemy import String, cast
from sqlmodel import Session, select

from app.models import LessonEditor, Task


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
        created_at=datetime.utcnow(),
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


def update_task(
    session: Session,
    task_id: int,
    status: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    duration: Optional[float] = None,
    result: Optional[dict] = None,
    error: Optional[str] = None,
) -> Optional[Task]:
    """Update task details"""
    task = session.get(Task, task_id)
    if not task:
        return None

    if status is not None:
        task.status = status
    if start_date is not None:
        task.start_date = start_date
    if end_date is not None:
        task.end_date = end_date
    if duration is not None:
        task.duration = duration
    if result is not None:
        task.result = result
    if error is not None:
        task.error = error

    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def delete_task(session: Session, task_id: int) -> bool:
    """Delete a task"""
    task = session.get(Task, task_id)
    if task:
        session.delete(task)
        session.commit()
        return True
    return False
