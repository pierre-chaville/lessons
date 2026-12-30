"""Extraction of lesson ideas (fake structured-output model, SQLite)."""

from collections.abc import Iterator
from types import SimpleNamespace

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.error_handlers import register_error_handlers
from app.core import auth
from app import crud
from app.core import database
from app.config import DEFAULT_CONFIG, normalize_config
from app.utils.hashid import encode_id
from app.models import Booklet, BookletItem, Lesson, LessonIdea, LessonIdeaExtraction, Task
from app.routers import booklets as booklets_router
from app.routers import lessons as lessons_router
from app.routers import tasks as tasks_router
from app.schemas.lesson_idea import ExtractedIdea, ExtractedPart, LessonExtraction
from app.services import lesson_ideas as service
from app.services.shared.edited_transcript import markdown_to_paragraphs
from app.services.shared.llm_utils import LLMOutputTruncatedError, invoke_structured

MARKDOWN = (
    "# La Megillah\n\n"
    "Les jours de Pourim ne disparaîtront *jamais* parmi les Juifs.\n\n"
    "Selon Shmuel, la Megillah fait partie du canon ; toucher le rouleau ne rend pas les mains impures.\n\n"
    "## Suite\nTexte collé au titre."
)


def _idea(**values) -> ExtractedIdea:
    fields = {
        "title": "Idée",
        "idea_type": "recit",
        "part_index": 1,
        "summary": "Résumé.",
        "paragraph_ids": ["P002"],
        "representative_verbatim": "Les jours de Pourim ne disparaîtront jamais",
    }
    return ExtractedIdea(**{**fields, **values})


def _extraction(*ideas: ExtractedIdea) -> LessonExtraction:
    return LessonExtraction(
        question_centrale=" Pourquoi ? ",
        fil_conducteur="Le fil.",
        parts=[ExtractedPart(part_index=1, title="Un"), ExtractedPart(part_index=2, title="Deux")],
        ideas=list(ideas),
    )


class FakeLLM:
    """Returns the given answers in turn; an exception is raised."""

    def __init__(self, *answers, metadata: dict | None = None) -> None:
        self.answers = list(answers)
        self.metadata = metadata or {}
        self.prompts: list[str] = []
        self.methods: list[str | None] = []

    def with_structured_output(self, schema, include_raw=False, method=None) -> "FakeLLM":
        assert include_raw
        self.methods.append(method)
        return self

    async def ainvoke(self, prompt: str) -> dict:
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        raw = SimpleNamespace(response_metadata=self.metadata)
        return {"raw": raw, "parsed": answer, "parsing_error": None}


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def lesson(session: Session) -> Lesson:
    row = Lesson(
        title="L",
        filename="l.mp3",
        edited_transcript={"markdown": MARKDOWN},
        edited_transcript_hebrew_mode="native",
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _use(monkeypatch: pytest.MonkeyPatch, llm: FakeLLM) -> None:
    monkeypatch.setattr(service, "load_config", lambda: normalize_config({}))
    monkeypatch.setattr("app.services.shared.llm_utils.get_llm_model", lambda **_kwargs: llm)
    monkeypatch.setattr("app.services.shared.llm_utils.STRUCTURED_RETRY_DELAY", 0)


def test_paragraph_numbers_match_the_edited_text_and_headings_are_not_citable() -> None:
    paragraphs = service.build_paragraphs(MARKDOWN)
    assert [p["text"] for p in paragraphs] == markdown_to_paragraphs(MARKDOWN)
    assert [p["id"] for p in paragraphs] == ["P001", "P002", "P003", "P004"]
    # A heading glued to its text is a normal paragraph.
    assert [p["is_heading"] for p in paragraphs] == [True, False, False, False]
    prompt = service.build_extraction_prompt("Consigne", DEFAULT_CONFIG["ideas"]["idea_types"], paragraphs)
    assert "## La Megillah" in prompt and "[P001]" not in prompt and "[P002] Les jours" in prompt
    assert "- recit: Rappel" in prompt


@pytest.mark.parametrize(
    ("verbatim", "found"),
    [
        ("les jours de pourim ne disparaitront jamais", True),
        ("« Les jours de Pourim […] parmi les Juifs »", True),
        # One word out of eight differs.
        ("Les jours de Pourim ne disparaîtront pas parmi", True),
        ("les Juifs de Pourim jamais les jours", False),
        ("Une phrase inventée par le modèle", False),
        ("...", False),
    ],
)
def test_verbatim_matching(verbatim: str, found: bool) -> None:
    text = "Rappel : les Juifs. Les jours de Pourim ne disparaîtront *jamais* parmi les Juifs."
    assert service.is_verbatim_found(verbatim, text) is found


def test_validation_fixes_or_drops_invalid_ideas() -> None:
    parts, ideas, report = service.validate_ideas(
        _extraction(
            _idea(paragraph_ids=["p3", "[P002]", "P002", "P099", "P001"], part_index=2),
            _idea(paragraph_ids=["P099"]),
            _idea(idea_type="Allegorie Sod", part_index=9, representative_verbatim="Rien à voir"),
            _idea(idea_type="inconnu"),
        ),
        service.build_paragraphs(MARKDOWN),
        DEFAULT_CONFIG["ideas"]["idea_types"],
    )
    assert [part.part_index for part in parts] == [1, 2]
    assert [idea.position for idea in ideas] == [1, 2, 3]
    assert ideas[0].paragraph_ids == ["P002", "P003"]
    assert ideas[0].verbatim_found is True
    # The type is matched without accents; an unknown part takes the previous idea's part.
    assert (ideas[1].idea_type, ideas[1].part_index, ideas[1].verbatim_found) == ("allégorie_sod", 2, False)
    assert ideas[2].idea_type is None
    assert report == {
        "dropped_ideas": 1,
        "unknown_paragraph_ids": 3,
        "unknown_types": 1,
        "unknown_parts": 1,
        "verbatims_not_found": 1,
    }


def test_validation_refuses_an_output_without_usable_idea() -> None:
    with pytest.raises(service.IdeaExtractionError):
        service.validate_ideas(
            _extraction(_idea(paragraph_ids=[])),
            service.build_paragraphs(MARKDOWN),
            DEFAULT_CONFIG["ideas"]["idea_types"],
        )


@pytest.mark.anyio
async def test_extraction_is_saved_and_a_new_one_becomes_current(session, lesson, monkeypatch) -> None:
    llm = FakeLLM(
        RuntimeError("provider down"),
        _extraction(_idea(title="Première")),
        _extraction(_idea(title="Seconde"), _idea()),
    )
    _use(monkeypatch, llm)

    first = await service.extract_lesson_ideas_async(session, lesson.id)
    assert first["ideas"] == 1 and len(llm.prompts) == 2  # retried once
    await service.extract_lesson_ideas_async(session, lesson.id)

    rows = session.exec(select(LessonIdeaExtraction).order_by(LessonIdeaExtraction.id)).all()
    assert [row.is_current for row in rows] == [False, True]
    assert len(session.exec(select(LessonIdea)).all()) == 3  # the previous ideas are kept
    current = service.get_lesson_ideas(session, lesson)
    assert [idea.title for idea in current.ideas] == ["Seconde", "Idée"]
    assert current.central_question == "Pourquoi ?"
    assert current.hebrew_mode == "native"
    assert rows[1].extraction_metadata["prompt_name"] == "Default"


@pytest.mark.anyio
async def test_ideas_are_outdated_when_the_edited_text_changes(session, lesson, monkeypatch) -> None:
    _use(monkeypatch, FakeLLM(_extraction(_idea())))
    await service.extract_lesson_ideas_async(session, lesson.id)
    assert service.get_lesson_ideas(session, lesson).is_outdated is False

    lesson.edited_transcript = {"markdown": "Nouveau paragraphe.\n\n" + MARKDOWN}
    session.add(lesson)
    session.commit()

    ideas = service.get_lesson_ideas(session, lesson)
    assert ideas.is_outdated is True
    # The cited paragraph is still the one that was read by the LLM.
    assert next(p.text for p in ideas.paragraphs if p.id == "P002").startswith("Les jours de Pourim")


@pytest.mark.anyio
async def test_failures_keep_the_previous_ideas(session, lesson, monkeypatch) -> None:
    _use(monkeypatch, FakeLLM(_extraction(_idea())))
    await service.extract_lesson_ideas_async(session, lesson.id)
    truncated = FakeLLM(_extraction(_idea()), metadata={"finish_reason": "length"})
    _use(monkeypatch, truncated)
    with pytest.raises(LLMOutputTruncatedError):
        await service.extract_lesson_ideas_async(session, lesson.id)
    assert len(truncated.prompts) == 1  # not retried
    assert len(service.get_lesson_ideas(session, lesson).ideas) == 1

    lesson.edited_transcript = {"markdown": "# Titre seul"}
    session.add(lesson)
    session.commit()
    with pytest.raises(service.IdeaExtractionError):
        await service.extract_lesson_ideas_async(session, lesson.id)


@pytest.mark.anyio
async def test_structured_call_falls_back_to_json_schema() -> None:
    answer = _extraction(_idea())
    llm = FakeLLM(RuntimeError("Error code: 400 - tool_choice is not supported"), answer)
    assert await invoke_structured(llm, LessonExtraction, "x") is answer
    assert llm.methods == [None, "json_schema"]


@pytest.mark.anyio
async def test_structured_call_reports_openai_truncation() -> None:
    error = type("LengthFinishReasonError", (Exception,), {})("length")
    with pytest.raises(LLMOutputTruncatedError):
        await invoke_structured(FakeLLM(error), LessonExtraction, "x")


def test_config_normalization() -> None:
    ideas = normalize_config(
        {
            "ideas": {
                "idea_types": [{"name": " recit "}, {"name": "recit"}, {"name": ""}, "x"],
                "prompts": [{"name": "A", "text": "t", "model_preset_id": "4", "max_tokens": "x"}],
            }
        }
    )["ideas"]
    assert ideas["idea_types"] == [{"name": "recit", "description": "", "summary_size": ""}]
    assert ideas["prompts"] == [{"name": "A", "text": "t", "model_preset_id": 4, "max_tokens": 16000}]
    assert len(normalize_config({})["ideas"]["idea_types"]) == 14


def _client(session: Session, role: str, user_id: str = "user_1") -> httpx.AsyncClient:
    app = FastAPI()
    register_error_handlers(app)
    for module in (lessons_router, tasks_router, booklets_router):
        app.include_router(module.router)
    app.dependency_overrides[auth.require_auth] = lambda: {"sub": user_id, "role": role}
    app.dependency_overrides[database.get_session] = lambda: session
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.anyio
async def test_readers_can_read_ideas(session, lesson, monkeypatch) -> None:
    url = f"/lessons/{encode_id(lesson.id)}/ideas"
    async with _client(session, "reader") as client:
        empty = await client.get(url)
        _use(monkeypatch, FakeLLM(_extraction(_idea())))
        await service.extract_lesson_ideas_async(session, lesson.id)
        response = await client.get(url)
        missing = await client.get(f"/lessons/{encode_id(9999)}/ideas")
    assert empty.status_code == 200 and empty.json() is None
    assert response.json()["ideas"][0]["paragraph_ids"] == ["P002"]
    assert missing.status_code == 404


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("summary", "mode", "terms"),
    [("La force d'עֲמָלֵק.", "native", ["עֲמָלֵק"]), ("La force d'Amalek.", "translit", [])],
)
async def test_hebrew_ideas_of_a_transliterated_lesson(
    session, lesson, monkeypatch, summary: str, mode: str, terms: list[str]
) -> None:
    lesson.edited_transcript_hebrew_mode = "translit"
    session.add(lesson)
    session.commit()
    crud.create_glossary_entry(session, {"hebrew": "עֲמָלֵק", "translit": "Amalek"})
    _use(monkeypatch, FakeLLM(_extraction(_idea(summary=summary))))
    await service.extract_lesson_ideas_async(session, lesson.id)

    async with _client(session, "reader") as client:
        ideas = (await client.get(f"/lessons/{encode_id(lesson.id)}/ideas")).json()
        found = (await client.get(f"/lessons/{encode_id(lesson.id)}/hebrew-terms")).json()
    # The paragraphs stay in the mode of the edited text.
    assert (ideas["hebrew_mode"], ideas["paragraphs_hebrew_mode"]) == (mode, "translit")
    assert [term["hebrew"] for term in found] == terms


@pytest.mark.anyio
async def test_only_assigned_editors_can_launch_an_extraction(session, lesson) -> None:
    booklet = Booklet(title="B")
    session.add(booklet)
    session.commit()
    session.add(BookletItem(booklet_id=booklet.id, position=1, item_type="lesson", lesson_id=lesson.id))
    session.commit()
    crud.set_lesson_editors(session, lesson.id, ["assigned"])
    task = {"task_type": "ideas", "parameters": {"lesson_id": lesson.id}}
    bulk = {"task_types": ["ideas"]}
    bulk_url = f"/booklets/{booklet.id}/tasks"

    async with _client(session, "reader") as client:
        assert (await client.post("/tasks", json=task)).status_code == 403
    async with _client(session, "editor", "other") as client:
        assert (await client.post("/tasks", json=task)).status_code == 403
        assert (await client.post(bulk_url, json=bulk)).status_code == 403
    async with _client(session, "editor", "assigned") as client:
        assert (await client.post("/tasks", json=task)).status_code == 200
        assert (await client.post(bulk_url, json=bulk)).status_code == 201

    tasks = session.exec(select(Task).order_by(Task.id)).all()
    assert [row.task_type for row in tasks] == ["ideas", "ideas"]
    assert [row.parameters["origin"] for row in tasks] == ["lesson", "booklet"]
