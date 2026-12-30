"""Integration tests for /speakers (SQLite, auth overridden, real ffmpeg)."""

import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.error_handlers import register_error_handlers
from app.core import auth
from app.core import database
from app.routers import speakers as speakers_router
from app.services.transcription.multimodal_transcribe import ffmpeg_executable


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _client(session: Session, role: str = "admin") -> httpx.AsyncClient:
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(speakers_router.router)
    app.dependency_overrides[auth.require_auth] = lambda: {"sub": "user_1", "role": role}
    app.dependency_overrides[database.get_session] = lambda: session
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _ffmpeg_available() -> bool:
    try:
        ffmpeg_executable()
        return True
    except Exception:  # noqa: BLE001 - any failure means "not available"
        return False


def _tone_wav(tmp_path: Path, seconds: float) -> bytes:
    """A stereo 44.1 kHz WAV sine tone, generated with ffmpeg."""
    target = tmp_path / f"tone_{seconds}.wav"
    subprocess.run(
        [
            ffmpeg_executable(), "-hide_banner", "-loglevel", "error", "-f", "lavfi",
            "-i", f"sine=frequency=440:duration={seconds}", "-ac", "2", str(target),
        ],
        check=True,
    )
    return target.read_bytes()


needs_ffmpeg = pytest.mark.skipif(not _ffmpeg_available(), reason="ffmpeg not installed")


@pytest.mark.anyio
async def test_create_list_update_delete(session: Session) -> None:
    async with _client(session) as client:
        first = (await client.post("/speakers", json={"name": "  Rav A  "})).json()
        second = (await client.post("/speakers", json={"name": "Public"})).json()
        assert first["name"] == "Rav A"
        assert (first["sort_order"], second["sort_order"]) == (0, 1)
        assert first["has_voice_sample"] is False

        listed = (await client.get("/speakers")).json()
        assert [s["name"] for s in listed] == ["Rav A", "Public"]

        renamed = await client.patch(f"/speakers/{second['id']}", json={"name": "Audience"})
        assert renamed.json()["name"] == "Audience"

        assert (await client.post("/speakers", json={"name": "   "})).status_code == 422

        assert (await client.delete(f"/speakers/{first['id']}")).status_code == 204
        assert (await client.get(f"/speakers/{first['id']}")).status_code == 404
        assert [s["name"] for s in (await client.get("/speakers")).json()] == ["Audience"]


@pytest.mark.anyio
async def test_reorder(session: Session) -> None:
    async with _client(session) as client:
        ids = [(await client.post("/speakers", json={"name": n})).json()["id"] for n in "ABC"]
        order = (await client.patch(f"/speakers/{ids[2]}/reorder", json={"direction": "up"})).json()
        assert [s["name"] for s in order] == ["A", "C", "B"]
        # Moving the first one up is a no-op.
        order = (await client.patch(f"/speakers/{ids[0]}/reorder", json={"direction": "up"})).json()
        assert [s["name"] for s in order] == ["A", "C", "B"]
        assert [s["sort_order"] for s in order] == [0, 1, 2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("role", "read_status", "write_status"),
    [("reader", 200, 403), ("editor", 200, 403), ("publisher", 200, 201), ("admin", 200, 201)],
)
async def test_permissions(session: Session, role: str, read_status: int, write_status: int) -> None:
    async with _client(session, role=role) as client:
        assert (await client.get("/speakers")).status_code == read_status
        assert (await client.post("/speakers", json={"name": "X"})).status_code == write_status


@pytest.mark.anyio
async def test_reader_cannot_upload_voice_sample(session: Session) -> None:
    async with _client(session) as client:
        speaker_id = (await client.post("/speakers", json={"name": "Rav"})).json()["id"]
    async with _client(session, role="reader") as client:
        response = await client.put(
            f"/speakers/{speaker_id}/voice-sample", files={"file": ("a.mp3", b"x", "audio/mpeg")}
        )
        assert response.status_code == 403


@needs_ffmpeg
@pytest.mark.anyio
async def test_voice_sample_is_reencoded_to_mono_mp3(session: Session, tmp_path: Path) -> None:
    wav = _tone_wav(tmp_path, 3)
    async with _client(session) as client:
        speaker_id = (await client.post("/speakers", json={"name": "Rav"})).json()["id"]
        response = await client.put(
            f"/speakers/{speaker_id}/voice-sample", files={"file": ("tone.wav", wav, "audio/wav")}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["has_voice_sample"] is True
        assert body["voice_sample_format"] == "mp3"
        assert 2.8 < body["voice_sample_duration"] < 3.3
        # 3 s at 64 kbit/s ≈ 24 KB, far below the 500 KB+ WAV.
        assert body["voice_sample_size"] < 40_000 < len(wav)

        audio = await client.get(f"/speakers/{speaker_id}/voice-sample")
        assert audio.status_code == 200
        assert audio.headers["content-type"] == "audio/mpeg"
        assert len(audio.content) == body["voice_sample_size"]

        listed = (await client.get("/speakers")).json()
        assert listed[0]["has_voice_sample"] is True

        cleared = (await client.delete(f"/speakers/{speaker_id}/voice-sample")).json()
        assert cleared["has_voice_sample"] is False
        assert (await client.get(f"/speakers/{speaker_id}/voice-sample")).status_code == 404


@needs_ffmpeg
@pytest.mark.anyio
async def test_voice_sample_rejects_invalid_and_too_long(session: Session, tmp_path: Path) -> None:
    async with _client(session) as client:
        speaker_id = (await client.post("/speakers", json={"name": "Rav"})).json()["id"]
        garbage = await client.put(
            f"/speakers/{speaker_id}/voice-sample", files={"file": ("x.mp3", b"not audio" * 50, "audio/mpeg")}
        )
        assert garbage.status_code == 422

        too_long = await client.put(
            f"/speakers/{speaker_id}/voice-sample",
            files={"file": ("long.wav", _tone_wav(tmp_path, 31), "audio/wav")},
        )
        assert too_long.status_code == 422
        assert "too long" in too_long.json()["detail"]
