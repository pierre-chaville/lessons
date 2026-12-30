"""Tasks router — /tasks endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session
from typing import List, Dict, Any

from app import config as config_module
from app import crud
from app.core.auth import require_roles, _extract_role
from app.core.database import get_session
from app.core.permissions import (
    ALL_LESSONS_ROLES,
    GLOSSARY_WRITE_ROLES,
    TASK_CANCEL_ROLES,
    TASK_CREATE_ROLES,
    TASK_READ_ROLES,
    TASK_TEST_ROLES,
)
from app.models.task import TASK_ORIGIN_LESSON
from app.schemas.task import TaskCreate, TaskPromptNamesResponse, TaskResponse
from app.services.shared.audit import log_event
from app.services.glossary.completion import GLOSSARY_TASK_TYPE
from app.services.lesson_ideas import IDEAS_TASK_TYPE
from app.services.synthesis.planning import SYNTHESIS_TASK_TYPES

router = APIRouter(prefix="/tasks", tags=["Tasks"])

VALID_TASK_TYPES = {
    "transcription",
    "correction",
    "edition",
    "extraction",
    "sources",
    "summary",
    "brief",
    IDEAS_TASK_TYPE,
}


def _is_editor_only(claims: Dict[str, Any]) -> bool:
    return _extract_role(claims) not in ALL_LESSONS_ROLES


def _ensure_assigned_editor(
    claims: Dict[str, Any], parameters: Dict[str, Any] | None, session: Session
) -> None:
    """Raise 403 if the caller is an editor not assigned to the lesson of the task.

    A task without a valid lesson is refused too. Publishers and admins are always allowed.
    """
    if not _is_editor_only(claims):
        return
    lesson_id = str((parameters or {}).get("lesson_id", ""))
    if not (lesson_id.isascii() and lesson_id.isdigit()) or not crud.is_lesson_editor(
        session, int(lesson_id), claims.get("sub", "")
    ):
        raise HTTPException(
            status_code=403,
            detail="You are not assigned as an editor for this lesson",
        )


@router.post("", response_model=TaskResponse)
def create_task(
    task: TaskCreate,
    session: Session = Depends(get_session),
    claims: Dict[str, Any] = Depends(require_roles(TASK_CREATE_ROLES)),
):
    """Create and launch a new background task. Editors must be assigned to the lesson."""
    role = _extract_role(claims)
    if task.task_type in SYNTHESIS_TASK_TYPES:
        # They need the checks of the booklet endpoints (role, booklet status, one step at a time).
        raise HTTPException(status_code=400, detail="Synthesis tasks are launched from the booklet")
    if task.task_type == GLOSSARY_TASK_TYPE and role not in GLOSSARY_WRITE_ROLES:
        # Glossary completion updates the glossary: publisher/admin only.
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    _ensure_assigned_editor(claims, task.parameters, session)
    parameters = dict(task.parameters or {})
    parameters["origin"] = TASK_ORIGIN_LESSON
    created = crud.create_task(
        session=session,
        task_type=task.task_type,
        parameters=parameters,
        created_by_id=claims.get("sub"),
    )
    lesson_id = (task.parameters or {}).get("lesson_id")
    if lesson_id and task.task_type in VALID_TASK_TYPES:
        log_event(
            session=session,
            actor={"sub": claims.get("sub"), "role": _extract_role(claims)},
            entity_type="lesson",
            entity_id=str(lesson_id),
            action="pipeline.rerun_requested",
            payload={"task_type": task.task_type, "task_id": created.id},
        )
        session.commit()
    return created


@router.get("", response_model=List[TaskResponse])
def get_tasks(
    session: Session = Depends(get_session),
    claims: Dict[str, Any] = Depends(require_roles(TASK_READ_ROLES)),
):
    """Get all tasks. Editors only get the tasks of the lessons they are assigned to."""
    if _is_editor_only(claims):
        return crud.get_tasks_for_editor(session, claims.get("sub", ""))
    return crud.get_all_tasks(session=session)


# Declared before /{task_id}, which would match it.
@router.get("/prompts", response_model=TaskPromptNamesResponse)
def get_task_prompt_names(
    _: Dict[str, Any] = Depends(require_roles(TASK_CREATE_ROLES)),
):
    """Names of the prompts to choose from when launching tasks.

    Editors cannot read the configuration: never return the prompt texts, models or limits here.
    """
    config = config_module.load_config()
    return TaskPromptNamesResponse(
        **{
            step: [prompt["name"] for prompt in (config.get(step) or {}).get("prompts") or []]
            for step in TaskPromptNamesResponse.model_fields
        }
    )


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(
    task_id: int,
    session: Session = Depends(get_session),
    claims: Dict[str, Any] = Depends(require_roles(TASK_READ_ROLES)),
):
    """Get a specific task by ID. Editors must be assigned to its lesson."""
    task = crud.get_task(session=session, task_id=task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    _ensure_assigned_editor(claims, task.parameters, session)
    return task


@router.delete("/{task_id}")
def delete_task(
    task_id: int,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(TASK_CANCEL_ROLES)),
):
    """Cancel (delete) a task. Admin only."""
    if not crud.delete_task(session=session, task_id=task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    return {"message": "Task deleted successfully"}


@router.post("/test/{task_type}", response_model=TaskResponse)
def create_test_task(
    task_type: str,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(TASK_TEST_ROLES)),
):
    """Create a test task for development/testing purposes. Admin only."""
    if task_type not in VALID_TASK_TYPES:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid task type. Must be: "
                + ", ".join(sorted(VALID_TASK_TYPES))
            ),
        )
    return crud.create_task(
        session=session,
        task_type=task_type,
        parameters={
            "test": True,
            "message": f"Test {task_type} task",
            "origin": TASK_ORIGIN_LESSON,
        },
        created_by_id=_.get("sub"),
    )
