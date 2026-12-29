"""Speakers router — /speakers endpoints (see AGENTS.md › Access Control › Speakers)."""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlmodel import Session

from app.core.auth import require_roles
from app.core.database import get_session
from app.schemas.speaker import SpeakerCreate, SpeakerReorderRequest, SpeakerResponse, SpeakerUpdate
from app.services import speakers as speaker_service
from app.services.speakers import SpeakerNotFoundError, VoiceSampleError

SPEAKER_READ_ROLES = ["reader", "editor", "publisher", "admin"]
SPEAKER_WRITE_ROLES = ["publisher", "admin"]

# MIME type of each stored voice sample format.
VOICE_SAMPLE_MEDIA_TYPES = {"mp3": "audio/mpeg", "wav": "audio/wav"}

router = APIRouter(prefix="/speakers", tags=["Speakers"])


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Speaker not found")


@router.get("", response_model=List[SpeakerResponse])
def list_speakers(
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_READ_ROLES)),
) -> List[SpeakerResponse]:
    """All speakers in display order; the first one is the default speaker of a lesson."""
    return [speaker_service.to_response(s) for s in speaker_service.list_speakers(session)]


@router.post("", response_model=SpeakerResponse, status_code=status.HTTP_201_CREATED)
def create_speaker(
    payload: SpeakerCreate,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_WRITE_ROLES)),
) -> SpeakerResponse:
    """Create a speaker, placed last in the display order."""
    return speaker_service.to_response(speaker_service.create_speaker(session, payload.name))


@router.get("/{speaker_id}", response_model=SpeakerResponse)
def get_speaker(
    speaker_id: int,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_READ_ROLES)),
) -> SpeakerResponse:
    try:
        return speaker_service.to_response(speaker_service.get_speaker(session, speaker_id))
    except SpeakerNotFoundError:
        raise _not_found()


@router.patch("/{speaker_id}", response_model=SpeakerResponse)
def update_speaker(
    speaker_id: int,
    payload: SpeakerUpdate,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_WRITE_ROLES)),
) -> SpeakerResponse:
    try:
        speaker = speaker_service.update_speaker(session, speaker_id, name=payload.name)
    except SpeakerNotFoundError:
        raise _not_found()
    return speaker_service.to_response(speaker)


@router.delete("/{speaker_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_speaker(
    speaker_id: int,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_WRITE_ROLES)),
) -> Response:
    try:
        speaker_service.delete_speaker(session, speaker_id)
    except SpeakerNotFoundError:
        raise _not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{speaker_id}/reorder", response_model=List[SpeakerResponse])
def reorder_speaker(
    speaker_id: int,
    body: SpeakerReorderRequest,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_WRITE_ROLES)),
) -> List[SpeakerResponse]:
    """Move a speaker up or down in the display order; returns the full new order."""
    try:
        speakers = speaker_service.move_speaker(session, speaker_id, body.direction)
    except SpeakerNotFoundError:
        raise _not_found()
    return [speaker_service.to_response(s) for s in speakers]


@router.get(
    "/{speaker_id}/voice-sample",
    response_class=Response,
    responses={200: {"content": {"audio/mpeg": {}}}},
)
def get_voice_sample(
    speaker_id: int,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_READ_ROLES)),
) -> Response:
    """The stored voice sample, as sent to the transcription model."""
    try:
        sample = speaker_service.get_voice_sample(session, speaker_id)
    except SpeakerNotFoundError:
        raise _not_found()
    if sample is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Speaker has no voice sample")
    data, audio_format = sample
    return Response(
        content=data,
        media_type=VOICE_SAMPLE_MEDIA_TYPES.get(audio_format, "application/octet-stream"),
        headers={"Cache-Control": "private, no-cache"},
    )


@router.put("/{speaker_id}/voice-sample", response_model=SpeakerResponse)
def upload_voice_sample(
    speaker_id: int,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_WRITE_ROLES)),
) -> SpeakerResponse:
    """Upload a voice sample (any audio format ffmpeg reads, 1–30 s); it is
    re-encoded to mono 64 kbit/s MP3 and replaces the previous one."""
    raw = file.file.read(speaker_service.MAX_VOICE_SAMPLE_UPLOAD_BYTES + 1)
    try:
        speaker = speaker_service.set_voice_sample(session, speaker_id, raw)
    except SpeakerNotFoundError:
        raise _not_found()
    except VoiceSampleError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return speaker_service.to_response(speaker)


@router.delete("/{speaker_id}/voice-sample", response_model=SpeakerResponse)
def delete_voice_sample(
    speaker_id: int,
    session: Session = Depends(get_session),
    _: Dict[str, Any] = Depends(require_roles(SPEAKER_WRITE_ROLES)),
) -> SpeakerResponse:
    try:
        speaker = speaker_service.clear_voice_sample(session, speaker_id)
    except SpeakerNotFoundError:
        raise _not_found()
    return speaker_service.to_response(speaker)
