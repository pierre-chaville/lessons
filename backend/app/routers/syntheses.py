"""Synthesis routers (AGENTS.md › Access Control › Syntheses).

- /booklets/{booklet_id}/synthesis: making the synthesis of a booklet, editors and above.
- /syntheses: reading the finished syntheses (`ready` booklets only), every role.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlmodel import Session

from app.core.auth import _extract_role, require_roles
from app.core.permissions import (
    SYNTHESIS_GENERATE_ROLES,
    SYNTHESIS_PUBLISHED_READ_ROLES,
    SYNTHESIS_READ_ROLES,
    SYNTHESIS_UPDATE_ROLES,
)
from app.core.database import get_session
from app.schemas.synthesis import (
    BookletSynthesisOverview,
    PublishedSynthesis,
    PublishedSynthesisList,
    SynthesisGroupRequest,
    SynthesisParagraph,
    SynthesisPlanRequest,
    SynthesisPlanUpdate,
    SynthesisSectionTextUpdate,
    SynthesisVersionResponse,
    SynthesisWriteRequest,
)
from app.schemas.task import TaskResponse
from app.schemas.user_preference import (
    HebrewDisplaySettings,
    HebrewPrimaryForm,
    HebrewSupplementForm,
    HebrewSupplementFrequency,
)
from app.services.synthesis import planning as synthesis_service
from app.services.synthesis import export as synthesis_export
from app.services.synthesis import publication as synthesis_publication
from app.services.synthesis import writing as synthesis_writing
from app.services.exports import ExportFormat
from app.services.synthesis.planning import SynthesisConflictError, SynthesisError, SynthesisNotFoundError

router = APIRouter(prefix="/booklets/{booklet_id}/synthesis", tags=["Syntheses"])
published_router = APIRouter(prefix="/syntheses", tags=["Syntheses"])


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


def _export_options(
    lang: str | None = Query(None),
    include_table_of_contents: bool = Query(True),
    include_cited_paragraphs: bool = Query(False),
    hebrew_primary: HebrewPrimaryForm | None = Query(None),
    hebrew_supplement: HebrewSupplementForm = Query("alternate"),
    hebrew_frequency: HebrewSupplementFrequency = Query("first"),
    hebrew_quotations: bool = Query(True),
) -> dict[str, Any]:
    """Options of an export. Without ``hebrew_primary``, Hebrew terms are exported as stored."""
    return {
        "language": lang,
        "include_table_of_contents": include_table_of_contents,
        "include_cited_paragraphs": include_cited_paragraphs,
        "hebrew_display": HebrewDisplaySettings(
            primary=hebrew_primary,
            supplement=hebrew_supplement,
            frequency=hebrew_frequency,
            quotations_in_hebrew=hebrew_quotations,
        )
        if hebrew_primary is not None
        else None,
    }


ExportOptions = Annotated[dict[str, Any], Depends(_export_options)]


def _export_response(
    session: Session, document: PublishedSynthesis, export_format: ExportFormat, options: dict[str, Any]
) -> Response:
    content, filename, media_type = synthesis_export.export_synthesis(
        session, document, export_format, **options
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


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


@router.post(
    "/versions/{version_id}/write", response_model=TaskResponse, status_code=status.HTTP_201_CREATED
)
def launch_writing(
    booklet_id: int,
    version_id: int,
    body: SynthesisWriteRequest,
    session: Session = Depends(get_session),
    claims: dict[str, Any] = Depends(require_roles(SYNTHESIS_GENERATE_ROLES)),
):
    """Write the missing sections, one section again, or all of them in a new version."""
    with _http_errors():
        return synthesis_writing.launch_writing(session, booklet_id, version_id, body, _actor(claims))


@router.get(
    "/versions/{version_id}/sections/{section_id}/paragraphs", response_model=list[SynthesisParagraph]
)
def get_section_paragraphs(
    booklet_id: int,
    version_id: int,
    section_id: int,
    session: Session = Depends(get_session),
    _: dict[str, Any] = Depends(require_roles(SYNTHESIS_READ_ROLES)),
):
    """Lesson paragraphs that the text of a section can cite."""
    with _http_errors():
        return synthesis_writing.get_section_paragraphs(session, booklet_id, version_id, section_id)


@router.put("/versions/{version_id}/sections/{section_id}/text", response_model=SynthesisVersionResponse)
def update_section_text(
    booklet_id: int,
    version_id: int,
    section_id: int,
    body: SynthesisSectionTextUpdate,
    session: Session = Depends(get_session),
    claims: dict[str, Any] = Depends(require_roles(SYNTHESIS_UPDATE_ROLES)),
):
    """Save the text of a section edited by hand."""
    with _http_errors():
        return synthesis_writing.update_section_text(
            session, booklet_id, version_id, section_id, body, _actor(claims)
        )


@router.get("/versions/{version_id}/exports/{export_format}")
def export_synthesis_version(
    booklet_id: int,
    version_id: int,
    export_format: ExportFormat,
    options: ExportOptions,
    session: Session = Depends(get_session),
    _: dict[str, Any] = Depends(require_roles(SYNTHESIS_READ_ROLES)),
) -> Response:
    """Export the written sections of any version."""
    with _http_errors():
        document = synthesis_publication.get_version_document(session, booklet_id, version_id)
        return _export_response(session, document, export_format, options)


@published_router.get("", response_model=PublishedSynthesisList)
def list_published_syntheses(
    session: Session = Depends(get_session),
    _: dict[str, Any] = Depends(require_roles(SYNTHESIS_PUBLISHED_READ_ROLES)),
):
    """Finished syntheses, latest first."""
    return synthesis_publication.list_published(session)


@published_router.get("/{booklet_id}", response_model=PublishedSynthesis)
def get_published_synthesis(
    booklet_id: int,
    session: Session = Depends(get_session),
    _: dict[str, Any] = Depends(require_roles(SYNTHESIS_PUBLISHED_READ_ROLES)),
):
    """Text of a finished synthesis, with the lesson paragraphs it cites."""
    with _http_errors():
        return synthesis_publication.get_published(session, booklet_id)


@published_router.get("/{booklet_id}/exports/{export_format}")
def export_published_synthesis(
    booklet_id: int,
    export_format: ExportFormat,
    options: ExportOptions,
    session: Session = Depends(get_session),
    _: dict[str, Any] = Depends(require_roles(SYNTHESIS_PUBLISHED_READ_ROLES)),
) -> Response:
    """Export a finished synthesis."""
    with _http_errors():
        document = synthesis_publication.get_published(session, booklet_id)
        return _export_response(session, document, export_format, options)
