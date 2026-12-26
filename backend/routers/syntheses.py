"""Synthesis router — /booklets/{booklet_id}/synthesis endpoints.

Editors and above. Readers will get dedicated endpoints limited to `ready` booklets
(AGENTS.md › Access Control › Syntheses).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session

from auth import _extract_role, require_roles
from database import get_session
from schemas.synthesis import (
    BookletSynthesisOverview,
    SynthesisGroupRequest,
    SynthesisPlanRequest,
    SynthesisPlanUpdate,
    SynthesisVersionResponse,
)
from schemas.task import TaskResponse
from services import synthesis as synthesis_service
from services.synthesis import SynthesisConflictError, SynthesisError, SynthesisNotFoundError

router = APIRouter(prefix="/booklets/{booklet_id}/synthesis", tags=["Syntheses"])

SYNTHESIS_READ_ROLES = ["editor", "publisher", "admin"]
SYNTHESIS_UPDATE_ROLES = ["editor", "publisher", "admin"]
SYNTHESIS_GENERATE_ROLES = ["publisher", "admin"]


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except SynthesisNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except SynthesisConflictError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except SynthesisError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(error)) from error


def _actor(claims: dict[str, Any]) -> dict[str, Any]:
    return {"sub": claims.get("sub"), "role": _extract_role(claims)}


@router.get("", response_model=BookletSynthesisOverview)
def get_synthesis_overview(
    booklet_id: int,
    session: Session = Depends(get_session),
    _: dict[str, Any] = Depends(require_roles(SYNTHESIS_READ_ROLES)),
):
    """State of the ideas of the lessons, versions and latest task."""
    with _http_errors():
        return synthesis_service.get_overview(session, booklet_id)


@router.post("/group", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def launch_grouping(
    booklet_id: int,
    body: SynthesisGroupRequest,
    session: Session = Depends(get_session),
    claims: dict[str, Any] = Depends(require_roles(SYNTHESIS_GENERATE_ROLES)),
):
    """Group the ideas of the included lessons in a new version."""
    with _http_errors():
        return synthesis_service.launch_grouping(session, booklet_id, body, _actor(claims))


@router.get("/versions/{version_id}", response_model=SynthesisVersionResponse)
def get_synthesis_version(
    booklet_id: int,
    version_id: int,
    session: Session = Depends(get_session),
    _: dict[str, Any] = Depends(require_roles(SYNTHESIS_READ_ROLES)),
):
    with _http_errors():
        return synthesis_service.get_version_detail(session, booklet_id, version_id)


@router.post(
    "/versions/{version_id}/plan", response_model=TaskResponse, status_code=status.HTTP_201_CREATED
)
def launch_plan(
    booklet_id: int,
    version_id: int,
    body: SynthesisPlanRequest,
    session: Session = Depends(get_session),
    claims: dict[str, Any] = Depends(require_roles(SYNTHESIS_GENERATE_ROLES)),
):
    """Make the plan of a version from its groups (in a new version if it already has one)."""
    with _http_errors():
        return synthesis_service.launch_plan(session, booklet_id, version_id, body, _actor(claims))


@router.put("/versions/{version_id}/plan", response_model=SynthesisVersionResponse)
def update_plan(
    booklet_id: int,
    version_id: int,
    body: SynthesisPlanUpdate,
    session: Session = Depends(get_session),
    claims: dict[str, Any] = Depends(require_roles(SYNTHESIS_UPDATE_ROLES)),
):
    """Save the plan edited by hand."""
    with _http_errors():
        return synthesis_service.update_plan(session, booklet_id, version_id, body, _actor(claims))


@router.post("/versions/{version_id}/current", status_code=status.HTTP_204_NO_CONTENT)
def make_version_current(
    booklet_id: int,
    version_id: int,
    session: Session = Depends(get_session),
    claims: dict[str, Any] = Depends(require_roles(SYNTHESIS_GENERATE_ROLES)),
) -> None:
    """Make an older version the current one again."""
    with _http_errors():
        synthesis_service.make_version_current(session, booklet_id, version_id, _actor(claims))
