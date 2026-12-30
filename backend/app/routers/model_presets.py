"""Model presets router — /model-presets endpoints."""

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app import crud
from app.core.auth import require_roles
from app.core.database import get_session
from app.core.permissions import MODEL_PRESET_READ_ROLES, MODEL_PRESET_WRITE_ROLES
from app.schemas.model_preset import (
    ModelPresetCreate,
    ModelPresetExport,
    ModelPresetImportRequest,
    ModelPresetImportResult,
    ModelPresetResponse,
    ModelPresetUpdate,
)
from app.services import model_preset_transfer

router = APIRouter(prefix="/model-presets", tags=["Model Presets"])


@router.get("", response_model=List[ModelPresetResponse])
def get_model_presets(
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(MODEL_PRESET_READ_ROLES)),
):
    """Get all model presets."""
    return crud.get_all_model_presets(session)


@router.get("/export", response_model=ModelPresetExport)
def export_model_presets(
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(MODEL_PRESET_READ_ROLES)),
):
    """Export all model presets as JSON, with their ids (referenced by configuration)."""
    return ModelPresetExport(
        exported_at=datetime.now(timezone.utc),
        presets=model_preset_transfer.export_model_presets(session),
    )


@router.post("/import", response_model=ModelPresetImportResult)
def import_model_presets(
    body: ModelPresetImportRequest,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(MODEL_PRESET_WRITE_ROLES)),
):
    """Upsert model presets by id: existing ids are overwritten, missing ids are
    created with that id. Presets absent from the file are left untouched."""
    return model_preset_transfer.import_model_presets(session, body.presets)


@router.get("/{preset_id}", response_model=ModelPresetResponse)
def get_model_preset(
    preset_id: int,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(MODEL_PRESET_READ_ROLES)),
):
    """Get a model preset by ID."""
    preset = crud.get_model_preset(session, preset_id)
    if not preset:
        raise HTTPException(status_code=404, detail="Model preset not found")
    return preset


@router.post("", response_model=ModelPresetResponse, status_code=201)
def create_model_preset(
    payload: ModelPresetCreate,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(MODEL_PRESET_WRITE_ROLES)),
):
    """Create a model preset."""
    return crud.create_model_preset(
        session,
        name=payload.name,
        provider=payload.provider,
        model_id=payload.model_id,
        temperature=payload.temperature,
        cost_input_per_m_tokens=payload.cost_input_per_m_tokens,
        cost_output_per_m_tokens=payload.cost_output_per_m_tokens,
        flex_cost_ratio=payload.flex_cost_ratio,
        thinking_mode=payload.thinking_mode,
        supports_audio_input=payload.supports_audio_input,
    )


@router.patch("/{preset_id}", response_model=ModelPresetResponse)
def update_model_preset(
    preset_id: int,
    payload: ModelPresetUpdate,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(MODEL_PRESET_WRITE_ROLES)),
):
    """Update a model preset."""
    preset = crud.update_model_preset(
        session,
        preset_id=preset_id,
        name=payload.name,
        provider=payload.provider,
        model_id=payload.model_id,
        temperature=payload.temperature,
        cost_input_per_m_tokens=payload.cost_input_per_m_tokens,
        cost_output_per_m_tokens=payload.cost_output_per_m_tokens,
        flex_cost_ratio=payload.flex_cost_ratio,
        thinking_mode=payload.thinking_mode,
        supports_audio_input=payload.supports_audio_input,
    )
    if not preset:
        raise HTTPException(status_code=404, detail="Model preset not found")
    return preset


@router.delete("/{preset_id}", status_code=204)
def delete_model_preset(
    preset_id: int,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(MODEL_PRESET_WRITE_ROLES)),
):
    """Delete a model preset."""
    deleted = crud.delete_model_preset(session, preset_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Model preset not found")
    return None
