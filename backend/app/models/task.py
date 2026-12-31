"""SQLModel table model for background tasks."""

from pydantic import NaiveDatetime
from sqlmodel import SQLModel, Field, Column
from sqlalchemy import JSON
from typing import Optional, Dict, Any
from datetime import datetime

# Launch origin selects which worker queue processes the task.
# Lesson-page tasks stay on their own queue so booklet bulk launches cannot block them.
TASK_ORIGIN_LESSON = "lesson"
TASK_ORIGIN_BOOKLET = "booklet"


class Task(SQLModel, table=True):
    """Background task tracking"""

    __tablename__ = "task"
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    task_type: str  # Type of task (e.g., "transcription", "correction", "summary")
    status: str = Field(default="pending")  # pending, running, completed, failed
    start_date: Optional[NaiveDatetime] = None  # When task started
    end_date: Optional[NaiveDatetime] = None  # When task completed/failed
    worker_id: Optional[str] = None  # Worker that runs the task
    heartbeat_at: Optional[NaiveDatetime] = None  # Last time this worker confirmed that it runs the task
    duration: Optional[float] = None  # Duration in seconds
    parameters: Optional[Dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON)
    )  # Task parameters
    result: Optional[Dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON)
    )  # Task result
    error: Optional[str] = None  # Error message if failed
    created_by_id: Optional[str] = None  # User who launched the task
    created_at: NaiveDatetime = Field(
        default_factory=datetime.utcnow
    )  # When task was created
