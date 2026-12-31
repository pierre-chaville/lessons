"""Pydantic schemas for task API requests and responses."""

from pydantic import BaseModel, ConfigDict
from typing import Optional, Dict, Any
from datetime import datetime


class TaskCreate(BaseModel):
    task_type: str
    parameters: Optional[Dict[str, Any]] = None


class TaskPromptNamesResponse(BaseModel):
    """Names of the prompts that can be chosen (``prompt_type``) when launching each step."""

    transcribe: list[str] = []
    correction: list[str] = []
    edition: list[str] = []
    extraction: list[str] = []
    sources: list[str] = []
    summary: list[str] = []
    ideas: list[str] = []


class TaskResponse(BaseModel):
    id: int
    task_type: str
    status: str
    start_date: Optional[datetime]
    end_date: Optional[datetime]
    duration: Optional[float]
    parameters: Optional[Dict[str, Any]]
    result: Optional[Dict[str, Any]]
    error: Optional[str]
    created_by_id: Optional[str]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
