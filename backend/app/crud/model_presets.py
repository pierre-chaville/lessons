"""Database access for LLM model presets."""

from datetime import datetime
from typing import List, Optional

from sqlmodel import Session, select

from app.models import ModelPreset


def create_model_preset(
    session: Session,
    name: str,
    provider: str,
    model_id: str,
    temperature: float = 0.7,
    cost_input_per_m_tokens: float = 0.0,
    cost_output_per_m_tokens: float = 0.0,
    flex_cost_ratio: float = 0.5,
    thinking_mode: Optional[dict] = None,
    supports_audio_input: bool = False,
) -> ModelPreset:
    """Create a new model preset."""
    preset = ModelPreset(
        name=name,
        provider=provider,
        model_id=model_id,
        temperature=temperature,
        cost_input_per_m_tokens=cost_input_per_m_tokens,
        cost_output_per_m_tokens=cost_output_per_m_tokens,
        flex_cost_ratio=flex_cost_ratio,
        thinking_mode=thinking_mode or {},
        supports_audio_input=supports_audio_input,
    )
    session.add(preset)
    session.commit()
    session.refresh(preset)
    return preset


def get_model_preset(session: Session, preset_id: int) -> Optional[ModelPreset]:
    """Get a model preset by ID."""
    return session.get(ModelPreset, preset_id)


def get_all_model_presets(session: Session) -> List[ModelPreset]:
    """Get all model presets."""
    statement = select(ModelPreset).order_by(ModelPreset.name)
    return list(session.exec(statement).all())


def update_model_preset(
    session: Session,
    preset_id: int,
    name: Optional[str] = None,
    provider: Optional[str] = None,
    model_id: Optional[str] = None,
    temperature: Optional[float] = None,
    cost_input_per_m_tokens: Optional[float] = None,
    cost_output_per_m_tokens: Optional[float] = None,
    flex_cost_ratio: Optional[float] = None,
    thinking_mode: Optional[dict] = None,
    supports_audio_input: Optional[bool] = None,
) -> Optional[ModelPreset]:
    """Update an existing model preset."""
    preset = session.get(ModelPreset, preset_id)
    if not preset:
        return None

    if name is not None:
        preset.name = name
    if provider is not None:
        preset.provider = provider
    if model_id is not None:
        preset.model_id = model_id
    if temperature is not None:
        preset.temperature = temperature
    if cost_input_per_m_tokens is not None:
        preset.cost_input_per_m_tokens = cost_input_per_m_tokens
    if cost_output_per_m_tokens is not None:
        preset.cost_output_per_m_tokens = cost_output_per_m_tokens
    if flex_cost_ratio is not None:
        preset.flex_cost_ratio = flex_cost_ratio
    if thinking_mode is not None:
        preset.thinking_mode = thinking_mode
    if supports_audio_input is not None:
        preset.supports_audio_input = supports_audio_input
    preset.updated_at = datetime.utcnow()

    session.add(preset)
    session.commit()
    session.refresh(preset)
    return preset


def delete_model_preset(session: Session, preset_id: int) -> bool:
    """Delete a model preset."""
    preset = session.get(ModelPreset, preset_id)
    if not preset:
        return False
    session.delete(preset)
    session.commit()
    return True
