"""Tests for the export Hebrew renderer (services.glossary.hebrew_display) and its use in lesson exports."""

from collections.abc import Iterator

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import crud
from app.core.error_handlers import register_error_handlers
from app.utils.hebrew_text import hebrew_consonants, normalize_hebrew
from app.models import Lesson
from app.schemas.user_preference import HebrewDisplaySettings
from app.services.exports import build_lesson_markdown_export
from app.services.glossary.hebrew_display import HebrewTerm, render_hebrew_terms, strip_hebrew_points

TESHUVA = "תְּשׁוּבָה"
EIN_OD = "אֵין עוֹד מִלְבַדּוֹ"
TORAH = "תּוֹרָה"


def _term(term_id: int, hebrew: str, **values) -> HebrewTerm:
    return HebrewTerm(
        id=term_id,
        hebrew=hebrew,
        hebrew_norm=normalize_hebrew(hebrew),
        hebrew_cons=hebrew_consonants(hebrew),
        **values,
    )


def _settings(primary="translit", supplement="alternate", frequency="first", quotations=True) -> HebrewDisplaySettings:
    return HebrewDisplaySettings(
        primary=primary, supplement=supplement, frequency=frequency, quotations_in_hebrew=quotations
    )


TERMS = [
    _term(1, TESHUVA, translit="techouva", translation="repentir"),
    _term(2, EIN_OD, translit="ein od milvado", type="quotation"),
    _term(3, TORAH, translit="Torah", display_mode="translit"),
]


def test_translit_with_hebrew_on_first_occurrence_only() -> None:
    text = f"La {TESHUVA} répare. Encore la {TESHUVA}."
    assert render_hebrew_terms(text, TERMS, _settings()) == (
        f"La techouva ({TESHUVA}) répare. Encore la techouva."
    )


def test_every_occurrence_and_sentence_start_capitalized() -> None:
    text = f"{TESHUVA} et {TESHUVA}"
    assert render_hebrew_terms(text, TERMS, _settings(frequency="every")) == (
        f"Techouva ({TESHUVA}) et techouva ({TESHUVA})"
    )


def test_translation_supplement_and_unvocalized_primary() -> None:
    text = f"la {TESHUVA}, la {TESHUVA}"
    rendered = render_hebrew_terms(text, TERMS, _settings(primary="unvocalized", supplement="translation"))
    plain = strip_hebrew_points(TESHUVA)
    assert rendered == f"la {plain} (repentir), la {plain}"


def test_quotation_stays_in_hebrew_and_translit_only_entries() -> None:
    text = f"Il dit {EIN_OD} dans la {TORAH}."
    assert render_hebrew_terms(text, TERMS, _settings()) == f"Il dit {EIN_OD} dans la Torah."


def test_unknown_words_kept_and_none_supplement() -> None:
    text = f"שָׁלוֹם et {TESHUVA}"
    assert render_hebrew_terms(text, TERMS, _settings(supplement="none")) == "שָׁלוֹם et techouva"
    assert render_hebrew_terms(text, TERMS, _settings(primary="unvocalized", supplement="none")) == (
        f"שלום et {strip_hebrew_points(TESHUVA)}"
    )


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _lesson(session: Session, **values) -> Lesson:
    lesson = Lesson(title="L", filename="l.mp3", **values)
    session.add(lesson)
    session.commit()
    session.refresh(lesson)
    return lesson


def test_summary_export_applies_chosen_display_on_hebrew_mode_only(session: Session) -> None:
    crud.create_glossary_entry(session, {"hebrew": TESHUVA, "translit": "techouva", "status": "validated"})
    native = _lesson(session, summary=f"La {TESHUVA}.", summary_hebrew_mode="native")
    translit = _lesson(session, summary=f"La {TESHUVA}.", summary_hebrew_mode="translit")

    markdown, _ = build_lesson_markdown_export(
        session=session, lesson=native, export_type="summary", hebrew_display=_settings()
    )
    assert f"La techouva ({TESHUVA})." in markdown

    # Without settings, or for a transliterated text, the stored text is exported.
    markdown, _ = build_lesson_markdown_export(session=session, lesson=native, export_type="summary")
    assert f"La {TESHUVA}." in markdown
    markdown, _ = build_lesson_markdown_export(
        session=session, lesson=translit, export_type="summary", hebrew_display=_settings()
    )
    assert f"La {TESHUVA}." in markdown


@pytest.mark.anyio
async def test_export_endpoint_reads_hebrew_query_params(session: Session) -> None:
    import httpx
    from fastapi import FastAPI

    from app.core import auth
    from app.core import database
    from app.utils.hashid import encode_id
    from app.routers import lessons as lessons_router

    crud.create_glossary_entry(
        session, {"hebrew": TESHUVA, "translit": "techouva", "translation": "repentir", "status": "validated"}
    )
    lesson = _lesson(session, summary=f"La {TESHUVA}, la {TESHUVA}.", summary_hebrew_mode="native")
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(lessons_router.router)
    app.dependency_overrides[auth.require_auth] = lambda: {"sub": "user_1", "role": "reader"}
    app.dependency_overrides[database.get_session] = lambda: session
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            f"/lessons/{encode_id(lesson.id)}/exports/summary",
            params={
                "format": "md",
                "hebrew_primary": "translit",
                "hebrew_supplement": "translation",
                "hebrew_frequency": "every",
            },
        )
        assert response.status_code == 200
        assert "La techouva (repentir), la techouva (repentir)." in response.text

        invalid = await client.get(
            f"/lessons/{encode_id(lesson.id)}/exports/summary",
            params={"format": "md", "hebrew_primary": "klingon"},
        )
        assert invalid.status_code == 422
