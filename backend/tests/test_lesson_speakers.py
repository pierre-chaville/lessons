"""Speakers of a lesson: default speaker, explicit list, permissions (SQLite)."""

from collections.abc import Iterator

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.error_handlers import register_error_handlers
from app.core import auth
from app.core import database
from app.utils.hashid import encode_id
from app.models import Lesson, LessonEditor
from app.routers import lessons as lessons_router
from app.routers import speakers as speakers_router
from app.services.transcription import speakers as speaker_service
from app.services.transcription.lesson_speakers import get_lesson_speakers


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _client(session: Session, role: str = "admin", user_id: str = "user_1") -> httpx.AsyncClient:
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(lessons_router.router)
    app.include_router(speakers_router.router)
    app.dependency_overrides[auth.require_auth] = lambda: {"sub": user_id, "role": role}
    app.dependency_overrides[database.get_session] = lambda: session
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _lesson(session: Session) -> Lesson:
    lesson = Lesson(title="L", filename="l.mp3")
    session.add(lesson)
    session.commit()
    session.refresh(lesson)
    return lesson


def _names(body: dict) -> list[str]:
    return [s["name"] for s in body["speakers"]]


@pytest.mark.anyio
async def test_lesson_without_speakers_uses_the_default_speaker(session: Session) -> None:
    lesson = _lesson(session)
    async with _client(session, role="reader") as client:
        body = (await client.get(f"/lessons/{encode_id(lesson.id)}")).json()
        assert body["speakers"] == [] and body["speakers_is_default"] is True

    rav = speaker_service.create_speaker(session, "Rav")
    guest = speaker_service.create_speaker(session, "Guest")
    async with _client(session, role="reader") as client:
        body = (await client.get(f"/lessons/{encode_id(lesson.id)}")).json()
        assert _names(body) == ["Rav"] and body["speakers_is_default"] is True

    # The default follows the display order.
    speaker_service.move_speaker(session, guest.id, "up")
    async with _client(session, role="reader") as client:
        assert _names((await client.get(f"/lessons/{encode_id(lesson.id)}")).json()) == ["Guest"]
    assert rav.id is not None


@pytest.mark.anyio
async def test_set_and_reset_lesson_speakers(session: Session) -> None:
    lesson = _lesson(session)
    rav = speaker_service.create_speaker(session, "Rav")
    audience = speaker_service.create_speaker(session, "Audience")
    url = f"/lessons/{encode_id(lesson.id)}"
    async with _client(session) as client:
        # Duplicates are ignored; the response follows the display order.
        body = (await client.patch(url, json={"speaker_ids": [audience.id, rav.id, rav.id]})).json()
        assert _names(body) == ["Rav", "Audience"] and body["speakers_is_default"] is False

        # Other fields leave the speakers untouched.
        body = (await client.patch(url, json={"title": "New"})).json()
        assert _names(body) == ["Rav", "Audience"]

        missing = await client.patch(url, json={"speaker_ids": [rav.id, 999]})
        assert missing.status_code == 404
        assert _names((await client.get(url)).json()) == ["Rav", "Audience"]

        body = (await client.patch(url, json={"speaker_ids": []})).json()
        assert _names(body) == ["Rav"] and body["speakers_is_default"] is True


@pytest.mark.anyio
async def test_deleting_a_speaker_removes_it_from_lessons(session: Session) -> None:
    lesson = _lesson(session)
    rav = speaker_service.create_speaker(session, "Rav")
    guest = speaker_service.create_speaker(session, "Guest")
    url = f"/lessons/{encode_id(lesson.id)}"
    async with _client(session) as client:
        await client.patch(url, json={"speaker_ids": [guest.id]})
        assert (await client.delete(f"/speakers/{guest.id}")).status_code == 204
        body = (await client.get(url)).json()
        assert _names(body) == ["Rav"] and body["speakers_is_default"] is True
    assert rav.id is not None


@pytest.mark.anyio
async def test_only_assigned_editors_can_set_speakers(session: Session) -> None:
    lesson = _lesson(session)
    rav = speaker_service.create_speaker(session, "Rav")
    url = f"/lessons/{encode_id(lesson.id)}"
    payload = {"speaker_ids": [rav.id]}
    async with _client(session, role="reader") as client:
        assert (await client.patch(url, json=payload)).status_code == 403
    async with _client(session, role="editor", user_id="ed_1") as client:
        assert (await client.patch(url, json=payload)).status_code == 403
    session.add(LessonEditor(lesson_id=lesson.id, user_id="ed_1"))
    session.commit()
    async with _client(session, role="editor", user_id="ed_1") as client:
        assert (await client.patch(url, json=payload)).status_code == 200


def test_get_lesson_speakers_can_load_voice_samples(session: Session) -> None:
    lesson_id = _lesson(session).id
    rav = speaker_service.create_speaker(session, "Rav")
    rav.voice_sample, rav.voice_sample_format, rav.voice_sample_size = b"mp3", "mp3", 3
    session.add(rav)
    session.commit()
    session.expunge_all()

    speakers, is_default = get_lesson_speakers(session, lesson_id, with_voice_samples=True)
    assert is_default and speakers[0].voice_sample == b"mp3"


def _mock_s3(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import lessons as lesson_service

    monkeypatch.setattr(lesson_service, "s3_enabled", lambda: True)
    monkeypatch.setattr(lesson_service, "rename_audio_object", lambda old, new: None)


@pytest.mark.anyio
async def test_create_lesson_with_speakers(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_s3(monkeypatch)
    speaker_service.create_speaker(session, "Rav")
    audience = speaker_service.create_speaker(session, "Audience")
    async with _client(session, role="publisher") as client:
        created = await client.post(
            "/lessons",
            json={"title": "L", "filename": "temp_1_l.mp3", "speaker_ids": [audience.id]},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert _names(body) == ["Audience"] and body["speakers_is_default"] is False

        default = (await client.post("/lessons", json={"title": "L2", "filename": "temp_2_l.mp3"})).json()
        assert _names(default) == ["Rav"] and default["speakers_is_default"] is True

        missing = await client.post(
            "/lessons", json={"title": "L3", "filename": "temp_3_l.mp3", "speaker_ids": [999]}
        )
        assert missing.status_code == 404
