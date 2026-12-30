"""Synthesis of a booklet: writing of the sections, citations, reader endpoints (fake LLM, SQLite)."""

from collections.abc import Iterator
from io import BytesIO
import re
from types import SimpleNamespace

from docx import Document
from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy import event, inspect, text
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.error_handlers import register_error_handlers
from app.core import auth
from app import crud
from app.core import database
from app.config import normalize_config
from app.models import (
    Booklet,
    BookletItem,
    BookletSynthesis,
    Lesson,
    LessonIdea,
    LessonIdeaExtraction,
    SynthesisChapter,
    SynthesisSection,
    Task,
)
from app.routers import syntheses as syntheses_router
from app.schemas.synthesis import SectionText, SynthesisWriteRequest
from app.services.synthesis import planning as synthesis, writing
from app.services.synthesis.citations import count_uncited_paragraphs, normalize_citations

ALLOWED = {"E1:P001", "E1:P002", "E12:P003"}


@pytest.mark.parametrize(
    ("raw", "expected", "unknown"),
    [
        ("Un fait [E1:P001].", "Un fait [E1:P001].", 0),
        # Several references in one bracket, with or without the extraction, and repeated.
        ("Un fait [E1:P001, P002; E12:P003, e1:p1].", "Un fait [E1:P001][E1:P002][E12:P003].", 0),
        ("Un fait (E1 : P1).", "Un fait [E1:P001].", 0),
        # Escaped by a markdown editor.
        (r"Un fait \[E1:P002\].", "Un fait [E1:P002].", 0),
        ("Un fait [E1:P009]. Suite [E1:P001][E9:P001].", "Un fait. Suite [E1:P001].", 2),
        ("Un [mot] et (une parenthèse) [P001]", "Un [mot] et (une parenthèse) [P001]", 0),
    ],
)
def test_citations_are_normalized(raw: str, expected: str, unknown: int) -> None:
    assert normalize_citations(raw, ALLOWED) == (expected, unknown)


def test_paragraphs_without_citation_are_counted() -> None:
    assert count_uncited_paragraphs("## Titre\n\nUn [E1:P001].\n\nDeux.\n \nTrois [mot].") == 2


class FakeLLM:
    """Answers with the text given for the section named in the prompt; an exception is raised."""

    def __init__(self, texts: dict[str, object]) -> None:
        self.texts = texts
        self.prompts: dict[str, str] = {}

    def with_structured_output(self, _schema, **_options) -> "FakeLLM":
        return self

    async def ainvoke(self, prompt: str) -> dict:
        title = re.search(r"Section à rédiger: (.*)", prompt)[1]
        self.prompts[title] = prompt
        answer = self.texts[title]
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return {
            "raw": SimpleNamespace(response_metadata={}),
            "parsed": SectionText(text=answer),
            "parsing_error": None,
        }


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda connection, _record: connection.execute("PRAGMA foreign_keys=ON"))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def version(session: Session) -> BookletSynthesis:
    """Two lessons (extractions 1 and 2) and a plan: C1 = A, B; C2 = C; D is not in the plan."""
    booklet = Booklet(title="Livret", booklet_type="synthesis")
    session.add(booklet)
    session.commit()
    ideas: list[LessonIdea] = []
    for number in (1, 2):
        lesson = Lesson(title=f"L{number}", filename=f"{number}.mp3")
        session.add(lesson)
        session.commit()
        session.add(BookletItem(booklet_id=booklet.id, position=number, item_type="lesson", lesson_id=lesson.id))
        extraction = LessonIdeaExtraction(
            lesson_id=lesson.id,
            paragraphs=[
                {"id": "P001", "index": 0, "text": "Un titre", "is_heading": True},
                {"id": "P002", "index": 1, "text": f"Texte {number}.2", "is_heading": False},
                {"id": "P003", "index": 2, "text": f"Texte {number}.3", "is_heading": False},
            ],
            source_hash="h",
            main_thread="f",
        )
        session.add(extraction)
        session.flush()
        for position, paragraph_id in enumerate(("P002", "P003"), start=1):
            idea = LessonIdea(
                extraction_id=extraction.id,
                position=position,
                part_index=1,
                title=f"I{number}.{position}",
                summary="Résumé",
                paragraph_ids=[paragraph_id],
                verbatim="Texte",
                verbatim_found=True,
            )
            session.add(idea)
            session.flush()
            ideas.append(idea)
    row = BookletSynthesis(
        booklet_id=booklet.id, version_number=1, title="Pourim", target_words=1000, extraction_ids=[1, 2]
    )
    session.add(row)
    session.flush()
    chapters = [SynthesisChapter(synthesis_id=row.id, position=i, title=f"C{i}") for i in (1, 2)]
    session.add_all(chapters)
    session.flush()
    for title, chapter, position, idea_ids in (
        ("A", chapters[0], 1, [ideas[0].id, ideas[2].id]),
        ("B", chapters[0], 2, [ideas[1].id]),
        ("C", chapters[1], 1, [ideas[3].id]),
        ("D", None, 1, [ideas[3].id]),
    ):
        session.add(
            SynthesisSection(
                synthesis_id=row.id,
                chapter_id=chapter.id if chapter else None,
                position=position,
                title=title,
                summary=f"Résumé {title}",
                idea_ids=idea_ids,
            )
        )
    session.commit()
    return row


def _use(monkeypatch: pytest.MonkeyPatch, **texts: object) -> FakeLLM:
    llm = FakeLLM(texts)
    monkeypatch.setattr(synthesis, "load_config", lambda: normalize_config({"provider": "x"}))
    monkeypatch.setattr("app.services.shared.llm_utils.get_llm_model", lambda **_kwargs: llm)
    monkeypatch.setattr("app.services.shared.llm_utils.STRUCTURED_RETRY_DELAY", 0)
    return llm


async def _write(session: Session, version: BookletSynthesis, **options) -> dict:
    return await writing.write_sections_async(
        session, version.booklet_id, version.id, SynthesisWriteRequest(**options)
    )


def _section(session: Session, title: str, version_id: int = 1) -> SynthesisSection:
    return session.exec(
        select(SynthesisSection).where(
            SynthesisSection.title == title, SynthesisSection.synthesis_id == version_id
        )
    ).one()


def _set_status(session: Session, version: BookletSynthesis, status: str) -> None:
    booklet = session.get(Booklet, version.booklet_id)
    booklet.status = status
    session.add(booklet)
    session.commit()


def _client(session: Session, role: str) -> httpx.AsyncClient:
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(syntheses_router.router)
    app.include_router(syntheses_router.published_router)
    app.dependency_overrides[auth.require_auth] = lambda: {"sub": "user_1", "role": role}
    app.dependency_overrides[database.get_session] = lambda: session
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.anyio
async def test_a_failed_section_does_not_lose_the_others_and_can_be_resumed(session, version, monkeypatch) -> None:
    llm = _use(
        monkeypatch,
        A="Début [E2:P002, E1:P002].\n\nSans source.\n\nFin [E1:P003].",
        B=RuntimeError("down"),
        C="Suite [E2:P003] puis [E2:P002].",
    )
    report = await _write(session, version)
    assert report["sections_written"] == 2
    assert [failure["title"] for failure in report["sections_failed"]] == ["B"]
    # E1:P003 is not a source of section A, nor E2:P002 of section C.
    assert report["validation"] == {"unknown_references": 2, "uncited_paragraphs": 2}
    assert set(llm.prompts) == {"A", "B", "C"}

    prompt = llm.prompts["B"]
    assert "   - B  <- section à rédiger" in prompt and "2. C2\n   - C\n" in prompt
    assert "- Section précédente: A. Résumé A" in prompt and "- Section suivante: C. Résumé C" in prompt
    assert '"references": ["E1:P003"]' in prompt and "[E1:P003] Texte 1.3" in prompt
    assert "Texte 1.2" not in prompt

    detail = synthesis.get_version_detail(session, version.booklet_id, version.id)
    # Numbers follow the order of the citations in the plan.
    assert [(c.number, c.reference, c.text) for c in detail.citations] == [
        (1, "E2:P002", "Texte 2.2"),
        (2, "E1:P002", "Texte 1.2"),
        (3, "E2:P003", "Texte 2.3"),
    ]
    _use(monkeypatch, B="Milieu [E1:P003].")
    assert (await _write(session, version))["sections_written"] == 1
    assert _section(session, "B").content == "Milieu [E1:P003]."
    with pytest.raises(synthesis.SynthesisError, match="no section to write"):
        await _write(session, version)


@pytest.mark.anyio
async def test_the_step_fails_when_nothing_is_written(session, version, monkeypatch) -> None:
    _use(monkeypatch, A=RuntimeError("down"), B="[E9:P001]", C=" ")
    with pytest.raises(synthesis.SynthesisError, match="No section could be written"):
        await _write(session, version)
    crud.delete_lesson(session, 2)
    with pytest.raises(synthesis.SynthesisError, match="no longer exist"):
        await _write(session, version, section_id=_section(session, "C").id)


@pytest.mark.anyio
async def test_a_section_edited_during_the_call_is_kept(session, version, monkeypatch) -> None:
    def edit() -> str:
        section = _section(session, "A")
        section.content, section.content_revision = "À la main", section.content_revision + 1
        session.add(section)
        session.commit()
        return "Texte du modèle [E1:P002]."

    _use(monkeypatch, A=edit, B="B [E1:P003].", C="C [E2:P003].")
    report = await _write(session, version)
    assert [failure["title"] for failure in report["sections_failed"]] == ["A"]
    assert _section(session, "A").content == "À la main"


@pytest.mark.anyio
async def test_writing_stops_when_the_booklet_is_locked(session, version, monkeypatch) -> None:
    def lock() -> str:
        _set_status(session, version, "ready")
        return "A [E1:P002]."

    monkeypatch.setattr(writing, "MAX_CONCURRENT_SECTIONS", 1)
    llm = _use(monkeypatch, A=lock, B="B [E1:P003].", C="C [E2:P003].")
    with pytest.raises(synthesis.SynthesisConflictError):
        await _write(session, version)
    assert set(llm.prompts) == {"A"}
    assert all(not section.content for section in session.exec(select(SynthesisSection)).all())


@pytest.mark.anyio
async def test_launching(session, version, monkeypatch) -> None:
    _use(monkeypatch, A="A [E1:P002].", B="B [E1:P003].", C="C [E2:P003].")
    url = f"/booklets/{version.booklet_id}/synthesis/versions/{version.id}/write"
    async with _client(session, "publisher") as client:

        async def launch(**body) -> httpx.Response:
            response = await client.post(url, json=body)
            if response.status_code == 201:
                assert (await client.post(url, json=body)).status_code == 409
                for task in session.exec(select(Task)).all():
                    session.delete(task)
                session.commit()
            return response

        created = (await launch(use_flex=True)).json()
        assert created["task_type"] == "synthesis_write"
        assert created["parameters"] == {
            "booklet_id": version.booklet_id,
            "version_id": version.id,
            "section_id": None,
            "use_flex": True,
            "origin": "booklet",
        }
        assert (await launch(section_id=_section(session, "D").id)).status_code == 400
        assert (await launch(section_id=999)).status_code == 404
        assert (await launch(section_id=1, rewrite_all=True)).status_code == 422
        await _write(session, version)
        assert (await launch()).status_code == 400
        assert (await launch(section_id=_section(session, "A").id)).status_code == 201

        # Writing everything again keeps the existing texts in the previous version.
        copy_id = (await launch(rewrite_all=True)).json()["parameters"]["version_id"]
        overview = (await client.get(f"/booklets/{version.booklet_id}/synthesis")).json()
        assert [(v["id"], v["is_current"], v["written_sections_count"]) for v in overview["versions"]] == [
            (copy_id, True, 0),
            (version.id, False, 3),
        ]
        copy = synthesis.get_version_detail(session, version.booklet_id, copy_id)
        assert copy.title == "Pourim"
        assert [[s.title for s in chapter.sections] for chapter in copy.chapters] == [["A", "B"], ["C"]]
        assert [s.title for s in copy.unplanned_sections] == ["D"]


@pytest.mark.anyio
async def test_editing_a_section(session, version, monkeypatch) -> None:
    _use(monkeypatch, A="A [E1:P002].", B="B [E1:P003].", C="C [E2:P003].")
    await _write(session, version)
    section_id = _section(session, "B").id
    base = f"/booklets/{version.booklet_id}/synthesis/versions/{version.id}/sections/{section_id}"
    async with _client(session, "editor") as client:
        assert (await client.get(f"{base}/paragraphs")).json() == [
            {"reference": "E1:P003", "lesson_id": 1, "text": "Texte 1.3"}
        ]
        # Any paragraph of the lessons can be cited, except headings.
        body = {"content_revision": 1, "content": " Neuf [E2:P002] [E1:P001].\n\nSeul. "}
        saved = await client.put(f"{base}/text", json=body)
        assert saved.status_code == 200
        section = saved.json()["chapters"][0]["sections"][1]
        assert section["content"] == "Neuf [E2:P002].\n\nSeul."
        assert section["is_edited"] and section["content_revision"] == 2
        assert section["content_report"] == {"unknown_references": 1, "uncited_paragraphs": 1}
        assert [c["reference"] for c in saved.json()["citations"]] == ["E1:P002", "E2:P002", "E2:P003"]
        assert (await client.put(f"{base}/text", json=body)).status_code == 409
        assert (await client.put(base.replace(str(section_id), "999") + "/text", json=body)).status_code == 404
        # Written again by the LLM: no longer a manual text.
        _use(monkeypatch, B="B2 [E1:P003].")
        await _write(session, version, section_id=section_id)
        assert not _section(session, "B").is_edited
        _set_status(session, version, "ready")
        body["content_revision"] = 3
        assert (await client.put(f"{base}/text", json=body)).status_code == 409


@pytest.mark.anyio
async def test_roles_of_the_writing_endpoints(session, version, monkeypatch) -> None:
    _use(monkeypatch)
    base = f"/booklets/{version.booklet_id}/synthesis/versions/{version.id}"
    section = f"{base}/sections/{_section(session, 'A').id}"
    async with _client(session, "reader") as client:
        assert (await client.post(f"{base}/write", json={})).status_code == 403
        assert (await client.get(f"{section}/paragraphs")).status_code == 403
        assert (await client.put(f"{section}/text", json={})).status_code == 403
    async with _client(session, "editor") as client:
        assert (await client.post(f"{base}/write", json={})).status_code == 403


@pytest.mark.anyio
async def test_readers_only_see_finished_syntheses(session, version, monkeypatch) -> None:
    crud.create_glossary_entry(session, {"hebrew": "עֲמָלֵק", "translit": "Amalek"})
    url = f"/syntheses/{version.booklet_id}"
    async with _client(session, "reader") as client:

        async def visible() -> bool:
            listed = [item["booklet_id"] for item in (await client.get("/syntheses")).json()["items"]]
            status_code = (await client.get(url)).status_code
            assert (listed, status_code) in (([version.booklet_id], 200), ([], 404))
            return bool(listed)

        _set_status(session, version, "ready")
        assert not await visible()  # nothing is written
        _set_status(session, version, "draft")
        _use(monkeypatch, A="עֲמָלֵק [E2:P002].", B=RuntimeError("down"), C=RuntimeError("down"))
        await _write(session, version)
        assert not await visible()
        _set_status(session, version, "ready")
        assert await visible()

        published = (await client.get(url)).json()
        assert published["title"] == "Pourim"
        # Neither empty sections nor working data (summaries, ideas, uncited paragraphs, lessons).
        section_id = _section(session, "A").id
        assert [chapter["sections"] for chapter in published["chapters"]] == [
            [{"id": section_id, "title": "A", "content": "עֲמָלֵק [E2:P002]."}]
        ]
        assert published["citations"] == [
            {"reference": "E2:P002", "number": 1, "lesson_id": 2, "text": "Texte 2.2"}
        ]
        assert [lesson["title"] for lesson in published["lessons"]] == ["L2"]
        assert [term["translit"] for term in published["hebrew_terms"]] == ["Amalek"]

        # The text of a deleted lesson is no longer readable, but its citation stays.
        crud.delete_lesson(session, 2)
        published = (await client.get(url)).json()
        assert published["citations"][0]["text"] is None and published["lessons"] == []

        _set_status(session, version, "archived")
        assert not await visible()
        booklet = session.get(Booklet, version.booklet_id)
        booklet.booklet_type = "collection"
        session.add(booklet)
        _set_status(session, version, "ready")
        assert not await visible()


@pytest.mark.anyio
async def test_export(session, version, monkeypatch) -> None:
    crud.create_glossary_entry(session, {"hebrew": "עֲמָלֵק", "translit": "Amalek"})
    _use(monkeypatch, A="# Titre\n\nעֲמָלֵק [E2:P002][E1:P002].", B=RuntimeError("down"), C="C [E2:P003].")
    base = f"/booklets/{version.booklet_id}/synthesis/versions/{version.id}/exports"
    published = f"/syntheses/{version.booklet_id}/exports"
    async with _client(session, "editor") as client:
        assert (await client.get(f"{base}/md")).status_code == 400  # no text
        await _write(session, version)
        markdown = (await client.get(f"{base}/md", params={"lang": "fr"})).text
        assert markdown == (
            "# Pourim\n\n## Table des matières\n\n1. C1\n   - A\n2. C2\n   - C\n\n---\n\n"
            "## 1. C1\n\n### A\n\n#### Titre\n\nעֲמָלֵק [1][2].\n\n## 2. C2\n\n### C\n\nC [3].\n\n"
            "---\n\n## Sources\n\n[1] L2, § 2\n\n[2] L1, § 2\n\n[3] L2, § 3\n"
        )
        options = {
            "include_table_of_contents": False,
            "include_cited_paragraphs": True,
            "hebrew_primary": "translit",
            "hebrew_supplement": "none",
        }
        markdown = (await client.get(f"{base}/md", params=options)).text
        assert "contents" not in markdown and "Amalek [1][2]." in markdown
        assert markdown.endswith("[1] L2, § 2\n\n> Texte 2.2\n\n[2] L1, § 2\n\n> Texte 1.2\n\n[3] L2, § 3\n\n> Texte 2.3\n")
        word = await client.get(f"{base}/docx")
        paragraphs = [paragraph.text for paragraph in Document(BytesIO(word.content)).paragraphs]
        assert "עֲמָלֵק [1][2]." in paragraphs and "[2] L1, § 2" in paragraphs
        assert (await client.get(f"{base}/odt")).status_code == 422
    async with _client(session, "reader") as client:
        assert (await client.get(f"{base}/md")).status_code == 403
        assert (await client.get(f"{published}/md")).status_code == 404
        _set_status(session, version, "ready")
        assert (await client.get(f"{published}/md")).status_code == 200
        crud.delete_lesson(session, 2)
        assert "[1] Deleted lesson\n\n[2] L1, § 2" in (await client.get(f"{published}/md")).text


@pytest.mark.anyio
@pytest.mark.parametrize("status", ["ready", "archived"])
async def test_writing_is_locked(session, version, monkeypatch, status: str) -> None:
    _use(monkeypatch)
    _set_status(session, version, status)
    base = f"/booklets/{version.booklet_id}/synthesis/versions/{version.id}"
    async with _client(session, "admin") as client:
        for body in ({}, {"rewrite_all": True}, {"section_id": 1}):
            assert (await client.post(f"{base}/write", json=body)).status_code == 409
        text_url = f"{base}/sections/{_section(session, 'A').id}/text"
        assert (await client.put(text_url, json={"content_revision": 0, "content": "x"})).status_code == 409
    assert session.exec(select(Task)).all() == []
    assert len(session.exec(select(BookletSynthesis)).all()) == 1


def test_startup_migration_adds_the_text_columns(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE synthesis_section (id INTEGER PRIMARY KEY, title VARCHAR NOT NULL)"))
        conn.execute(text("INSERT INTO synthesis_section (title) VALUES ('S')"))
    monkeypatch.setattr(database, "engine", engine)
    database._ensure_synthesis_section_content()
    database._ensure_synthesis_section_content()  # idempotent
    model_columns = {column["name"] for column in inspect(engine).get_columns("synthesis_section")}
    assert {"content", "content_revision", "is_edited", "content_report"} <= model_columns
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT content, content_revision, is_edited, content_report FROM synthesis_section")
        ).one()
    assert tuple(row) == ("", 0, 0, None)
