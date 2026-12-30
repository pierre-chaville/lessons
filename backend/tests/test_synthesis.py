"""Synthesis of a booklet: grouping of ideas, plan, versions (fake LLM, SQLite)."""

from collections.abc import Iterator
from types import SimpleNamespace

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
from app.config import DEFAULT_CONFIG, normalize_config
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
from app.routers import booklets as booklets_router
from app.routers import syntheses as syntheses_router
from app.routers import tasks as tasks_router
from app.schemas.synthesis import (
    Assignment,
    AssignmentResult,
    GroupedIdeasResult,
    IdeaGroup,
    PlanChapter,
    PlanResult,
    SynthesisGroupRequest,
    SynthesisPlanRequest,
)
from app.services.synthesis import planning as service
from app.services.lesson_ideas import build_paragraphs, compute_source_hash


class FakeLLM:
    """Returns the given answers in turn; an exception is raised."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def with_structured_output(self, _schema, **_options) -> "FakeLLM":
        return self

    async def ainvoke(self, prompt: str) -> dict:
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return {"raw": SimpleNamespace(response_metadata={}), "parsed": answer, "parsing_error": None}


def _groups(*idea_ids: list[int]) -> GroupedIdeasResult:
    return GroupedIdeasResult(
        groups=[IdeaGroup(title=f"G{i}", summary=f"s{i}", idea_ids=ids) for i, ids in enumerate(idea_ids, 1)]
    )


def _plan(*indices: list[int]) -> PlanResult:
    return PlanResult(
        title="Pourim",
        chapters=[PlanChapter(title=f"C{i}", summary="", group_indices=ids) for i, ids in enumerate(indices, 1)],
    )


def _placements(**items: int) -> AssignmentResult:
    return AssignmentResult(
        assignments=[Assignment(item_id=int(key[1:]), target_id=value) for key, value in items.items()]
    )


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    # Cascades must work as on PostgreSQL.
    event.listen(engine, "connect", lambda connection, _record: connection.execute("PRAGMA foreign_keys=ON"))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture
def booklet(session: Session) -> Booklet:
    """A synthesis booklet with two lessons of three ideas each."""
    row = Booklet(title="B", booklet_type="synthesis")
    session.add(row)
    session.commit()
    for number in (1, 2):
        lesson = Lesson(title=f"L{number}", filename=f"{number}.mp3", edited_transcript={"markdown": "Texte."})
        session.add(lesson)
        session.commit()
        session.add(BookletItem(booklet_id=row.id, position=number, item_type="lesson", lesson_id=lesson.id))
        _extract(session, lesson.id)
    return row


def _extract(session: Session, lesson_id: int) -> LessonIdeaExtraction:
    for previous in session.exec(
        select(LessonIdeaExtraction).where(LessonIdeaExtraction.lesson_id == lesson_id)
    ).all():
        previous.is_current = False
        session.add(previous)
    session.flush()
    paragraphs = build_paragraphs("Texte.")
    extraction = LessonIdeaExtraction(
        lesson_id=lesson_id, paragraphs=paragraphs, source_hash=compute_source_hash(paragraphs), main_thread="f"
    )
    session.add(extraction)
    session.flush()
    for position in (1, 2, 3):
        session.add(
            LessonIdea(
                extraction_id=extraction.id,
                position=position,
                part_index=1,
                title=f"I{lesson_id}.{position}",
                summary="Résumé",
                paragraph_ids=["P001"],
                verbatim="Texte",
                verbatim_found=True,
            )
        )
    session.commit()
    return extraction


def _use(monkeypatch: pytest.MonkeyPatch, *answers) -> FakeLLM:
    llm = FakeLLM(*answers)
    monkeypatch.setattr(service, "load_config", lambda: normalize_config({"provider": "x"}))
    monkeypatch.setattr("app.services.shared.llm_utils.get_llm_model", lambda **_kwargs: llm)
    monkeypatch.setattr("app.services.shared.llm_utils.STRUCTURED_RETRY_DELAY", 0)
    return llm


async def _group(session: Session, booklet: Booklet, **options) -> dict:
    return await service.group_ideas_async(session, booklet.id, SynthesisGroupRequest(**options))


async def _make_plan(session: Session, booklet: Booklet, version_id: int) -> dict:
    return await service.plan_synthesis_async(session, booklet.id, version_id, SynthesisPlanRequest())


def _titles(session: Session, detail, idea_ids: list[int]) -> list[str]:
    by_id = {idea.id: idea.title for idea in detail.ideas}
    return [by_id[idea_id] for idea_id in idea_ids]


@pytest.mark.parametrize(
    ("words", "ideas", "expected"),
    # 37.5 groups for the target; only 5 possible with 10 ideas; never less than one group.
    [(15000, 1000, (30, 45)), (15000, 10, (4, 6)), (500, 1, (1, 1))],
)
def test_group_range_follows_the_target_and_the_ideas(words: int, ideas: int, expected: tuple) -> None:
    assert service.suggest_group_range(words, ideas) == expected


@pytest.mark.anyio
async def test_grouping_places_each_idea_once_and_repairs_the_forgotten_ones(session, booklet, monkeypatch) -> None:
    llm = _use(
        monkeypatch,
        RuntimeError("provider down"),
        # 2 is repeated, 99 is unknown, 4 to 6 are forgotten; the last group becomes empty.
        _groups([1, 2, 99], [2, 3], [1]),
        # 5 goes to an unknown group and 6 is still forgotten.
        _placements(i4=1, i5=7),
    )
    report = await _group(session, booklet, angle="La joie", min_groups=2, max_groups=3)

    assert "La joie" in llm.prompts[1] and "entre 2 et 3" in llm.prompts[1]
    assert '"idea_id": 4, "cours": "C2"' in llm.prompts[1] and "- C2: L2" in llm.prompts[1]
    assert '"item_id": 4' in llm.prompts[2] and '"item_id": 1,' not in llm.prompts[2]
    assert report["validation"] == {"unknown_ids": 1, "duplicate_ids": 2, "forgotten": 3, "unassigned": 2}
    detail = service.get_version_detail(session, booklet.id, report["version_id"])
    assert detail.is_current and detail.chapters == []
    assert [_titles(session, detail, s.idea_ids) for s in detail.unplanned_sections] == [
        ["I1.1", "I1.2"],
        ["I1.3", "I2.1"],
    ]
    assert _titles(session, detail, detail.unassigned_idea_ids) == ["I2.2", "I2.3"]


@pytest.mark.anyio
async def test_a_failed_repair_keeps_the_groups(session, booklet, monkeypatch) -> None:
    _use(monkeypatch, _groups([1, 2, 3]), *[RuntimeError("down")] * 3)
    report = await _group(session, booklet)
    assert report["groups"] == 1 and report["validation"]["unassigned"] == 3


@pytest.mark.anyio
async def test_nothing_is_saved_without_usable_group_or_ideas(session, booklet, monkeypatch) -> None:
    _use(monkeypatch, _groups([99]))
    with pytest.raises(service.SynthesisError, match="no usable group"):
        await _group(session, booklet)
    for idea in session.exec(select(LessonIdea)).all():
        session.delete(idea)
    session.commit()
    with pytest.raises(service.SynthesisError, match="No ideas"):
        await _group(session, booklet)
    assert session.exec(select(BookletSynthesis)).all() == []


@pytest.mark.anyio
async def test_plan_completes_the_version_then_a_new_plan_makes_another_one(session, booklet, monkeypatch) -> None:
    _use(
        monkeypatch,
        _groups([1, 2], [3, 4], [5, 6]),
        _plan([3], [1]),
        _placements(i2=0),
        _plan([1, 2, 3]),
    )
    first = (await _group(session, booklet))["version_id"]
    assert (await _make_plan(session, booklet, first))["version_id"] == first
    detail = service.get_version_detail(session, booklet.id, first)
    assert detail.title == "Pourim"
    assert [[s.title for s in chapter.sections] for chapter in detail.chapters] == [["G3", "G2"], ["G1"]]
    assert detail.unplanned_sections == []

    second = await _make_plan(session, booklet, first)
    assert second["version_number"] == 2
    unchanged = service.get_version_detail(session, booklet.id, first)
    assert not unchanged.is_current
    assert [c.sections for c in unchanged.chapters] == [c.sections for c in detail.chapters]
    copy = service.get_version_detail(session, booklet.id, second["version_id"])
    # The groups are numbered in reading order: G3, G2, G1.
    assert copy.is_current and [s.title for s in copy.chapters[0].sections] == ["G3", "G2", "G1"]
    assert not {s.id for s in copy.chapters[0].sections} & {s.id for c in detail.chapters for s in c.sections}


@pytest.mark.anyio
async def test_nothing_is_saved_when_the_booklet_was_locked_during_the_call(session, booklet, monkeypatch) -> None:
    _use(monkeypatch, _groups([1, 2, 3, 4, 5, 6]))
    booklet.status = "ready"
    session.add(booklet)
    session.commit()
    with pytest.raises(service.SynthesisConflictError):
        await _group(session, booklet)
    assert session.exec(select(BookletSynthesis)).all() == []


def _client(session: Session, role: str) -> httpx.AsyncClient:
    app = FastAPI()
    register_error_handlers(app)
    for module in (syntheses_router, booklets_router, tasks_router):
        app.include_router(module.router)
    app.dependency_overrides[auth.require_auth] = lambda: {"sub": "user_1", "role": role}
    app.dependency_overrides[database.get_session] = lambda: session
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.anyio
async def test_roles(session, booklet, monkeypatch) -> None:
    _use(monkeypatch, _groups([1, 2, 3, 4, 5, 6]))
    version_id = (await _group(session, booklet))["version_id"]
    base = f"/booklets/{booklet.id}/synthesis"
    version = f"{base}/versions/{version_id}"
    async with _client(session, "reader") as client:
        for method, url in (
            ("GET", base),
            ("GET", version),
            ("POST", f"{base}/group"),
            ("POST", f"{version}/plan"),
            ("PUT", f"{version}/plan"),
            ("POST", f"{version}/current"),
        ):
            assert (await client.request(method, url, json={})).status_code == 403, url
    async with _client(session, "editor") as client:
        assert (await client.get(base)).status_code == 200
        assert (await client.get(version)).status_code == 200
        assert (await client.post(f"{base}/group", json={})).status_code == 403
        assert (await client.post(f"{version}/plan", json={})).status_code == 403
        assert (await client.post(f"{version}/current")).status_code == 403
        # Allowed to edit: refused only because the body is invalid.
        assert (await client.put(f"{version}/plan", json={})).status_code == 422
        # The checks of the booklet endpoints cannot be bypassed.
        for task_type in ("synthesis_group", "synthesis_plan", "synthesis_write"):
            body = {"task_type": task_type, "parameters": {"booklet_id": booklet.id}}
            assert (await client.post("/tasks", json=body)).status_code == 400
            bulk = await client.post(f"/booklets/{booklet.id}/tasks", json={"task_types": [task_type]})
            assert bulk.status_code == 400
    assert session.exec(select(Task)).all() == []


@pytest.mark.anyio
async def test_only_one_step_runs_at_a_time(session, booklet, monkeypatch) -> None:
    _use(monkeypatch)
    url = f"/booklets/{booklet.id}/synthesis"
    async with _client(session, "publisher") as client:
        created = await client.post(f"{url}/group", json={"angle": " La joie ", "use_flex": True})
        assert created.status_code == 201
        assert created.json()["parameters"]["origin"] == "booklet"
        assert created.json()["parameters"]["angle"] == "La joie"
        assert (await client.post(f"{url}/group", json={})).status_code == 409
        assert (await client.get(url)).json()["task"]["status"] == "pending"
        task = session.exec(select(Task)).one()
        task.status, task.error = "failed", "boom"
        session.add(task)
        session.commit()
        assert (await client.get(url)).json()["task"]["error"] == "boom"
        assert (await client.post(f"{url}/group", json={})).status_code == 201
        assert (await client.post(f"{url}/group", json={"min_groups": 5})).status_code == 422
        assert (await client.post(f"{url}/group", json={"min_groups": 5, "max_groups": 2})).status_code == 422


@pytest.mark.anyio
@pytest.mark.parametrize("change", [{"booklet_type": "collection"}, {"status": "ready"}, {"status": "archived"}])
async def test_the_synthesis_is_locked(session, booklet, monkeypatch, change: dict) -> None:
    _use(monkeypatch, _groups([1, 2, 3, 4, 5, 6]))
    version_id = (await _group(session, booklet))["version_id"]
    detail = service.get_version_detail(session, booklet.id, version_id)
    for key, value in change.items():
        setattr(booklet, key, value)
    session.add(booklet)
    session.commit()
    url = f"/booklets/{booklet.id}/synthesis"
    section = {"id": detail.unplanned_sections[0].id, "title": "T"}
    async with _client(session, "admin") as client:
        assert (await client.post(f"{url}/group", json={})).status_code == 409
        assert (await client.post(f"{url}/versions/{version_id}/plan", json={})).status_code == 409
        assert (await client.post(f"{url}/versions/{version_id}/current")).status_code == 409
        body = {"revision": detail.revision, "unplanned_sections": [section]}
        assert (await client.put(f"{url}/versions/{version_id}/plan", json=body)).status_code == 409
        assert (await client.get(f"{url}/versions/{version_id}")).status_code == 200


@pytest.mark.anyio
async def test_editing_the_plan(session, booklet, monkeypatch) -> None:
    _use(monkeypatch, _groups([1, 2], [3, 4], [5, 6]), _plan([1, 2], [3]))
    version_id = (await _group(session, booklet))["version_id"]
    await _make_plan(session, booklet, version_id)
    url = f"/booklets/{booklet.id}/synthesis/versions/{version_id}"
    async with _client(session, "editor") as client:
        before = (await client.get(url)).json()
        (first, second), (third,) = (chapter["sections"] for chapter in before["chapters"])
        body = {
            "revision": before["revision"],
            "title": "Nouveau titre",
            # The first chapter is removed, a new one comes before the second.
            "chapters": [
                {"id": None, "title": "Neuf", "summary": "", "sections": [second]},
                {**before["chapters"][1], "title": "Renommé", "sections": [third, {**first, "title": "S1"}]},
            ],
            "unplanned_sections": [],
        }
        saved = await client.put(f"{url}/plan", json=body)
        assert saved.status_code == 200
        after = saved.json()
        assert after["title"] == "Nouveau titre" and after["revision"] > before["revision"]
        assert [(c["title"], [s["title"] for s in c["sections"]]) for c in after["chapters"]] == [
            ("Neuf", ["G2"]),
            ("Renommé", ["G3", "S1"]),
        ]
        assert after["chapters"][1]["sections"][1]["idea_ids"] == first["idea_ids"]
        assert len(session.exec(select(SynthesisChapter)).all()) == 2

        # Another user still has the previous revision.
        assert (await client.put(f"{url}/plan", json=body)).status_code == 409
        body["revision"] = after["revision"]
        body["chapters"] = [{"title": "Tout", "sections": [first, second]}]
        assert (await client.put(f"{url}/plan", json=body)).status_code == 400  # a section is missing
        body["chapters"] = [{"id": 999, "title": "Tout", "sections": [first, second, third]}]
        assert (await client.put(f"{url}/plan", json=body)).status_code == 400
        body["chapters"] = [{"title": " ", "sections": [first, second, third]}]
        assert (await client.put(f"{url}/plan", json=body)).status_code == 422
        assert (await client.get(url)).json() == after


@pytest.mark.anyio
async def test_versions_and_state_of_the_lessons(session, booklet, monkeypatch) -> None:
    _use(monkeypatch, _groups([1, 2, 3, 4, 5, 6]), _groups([1, 2, 3], [4, 5, 6]))
    first = (await _group(session, booklet))["version_id"]
    await _group(session, booklet)
    url = f"/booklets/{booklet.id}/synthesis"
    async with _client(session, "publisher") as client:
        assert (await client.post(f"{url}/versions/{first}/current")).status_code == 204
        assert (await client.post(f"{url}/versions/999/current")).status_code == 404
        overview = (await client.get(url)).json()
        assert [(v["version_number"], v["is_current"], v["sections_count"]) for v in overview["versions"]] == [
            (2, False, 2),
            (1, True, 1),
        ]
        assert not any(v["is_outdated"] for v in overview["versions"])
        assert [(s["ideas_state"], s["ideas_count"]) for s in overview["lessons"]] == [("ready", 3)] * 2

        lessons = session.exec(select(Lesson).order_by(Lesson.id)).all()
        lessons[0].edited_transcript = {"markdown": "Autre texte."}
        session.add(lessons[0])
        _extract(session, lessons[1].id)
        crud.create_task(session, "ideas", {"lesson_id": lessons[1].id})
        overview = (await client.get(url)).json()
        assert [s["ideas_state"] for s in overview["lessons"]] == ["outdated", "in_progress"]
        assert all(v["is_outdated"] for v in overview["versions"])
        # The version keeps the ideas it was made from.
        assert len((await client.get(f"{url}/versions/{first}")).json()["ideas"]) == 6


@pytest.mark.anyio
async def test_hebrew_terms_of_a_version(session, booklet, monkeypatch) -> None:
    crud.create_glossary_entry(session, {"hebrew": "עֲמָלֵק", "translit": "Amalek"})
    crud.create_glossary_entry(session, {"hebrew": "שַׁבָּת", "translit": "chabbat"})
    groups = _groups([1, 2, 3, 4, 5, 6])
    groups.groups[0].title = "La force d'עֲמָלֵק"
    _use(monkeypatch, groups)
    version_id = (await _group(session, booklet))["version_id"]
    detail = service.get_version_detail(session, booklet.id, version_id)
    assert [term.translit for term in detail.hebrew_terms] == ["Amalek"]


@pytest.mark.anyio
async def test_deleting_the_booklet_deletes_its_versions(session, booklet, monkeypatch) -> None:
    _use(monkeypatch, _groups([1, 2, 3], [4, 5, 6]), _plan([1], [2]))
    await _make_plan(session, booklet, (await _group(session, booklet))["version_id"])
    async with _client(session, "admin") as client:
        assert (await client.delete(f"/booklets/{booklet.id}")).status_code == 204
    for model in (BookletSynthesis, SynthesisChapter, SynthesisSection):
        assert session.exec(select(model)).all() == []


@pytest.mark.anyio
async def test_booklet_type_and_launch_limited_to_some_lessons(session, booklet) -> None:
    lesson_ids = session.exec(select(Lesson.id).order_by(Lesson.id)).all()
    async with _client(session, "publisher") as client:
        created = (await client.post("/booklets", json={"title": "N"})).json()
        assert created["booklet_type"] == "collection"
        changed = await client.patch(f"/booklets/{created['id']}", json={"booklet_type": "synthesis"})
        assert changed.json()["booklet_type"] == "synthesis"
        body = {"task_types": ["ideas"], "lesson_ids": [lesson_ids[1], 999]}
        launched = await client.post(f"/booklets/{booklet.id}/tasks", json=body)
        assert launched.json()["lesson_ids"] == [lesson_ids[1]]


def test_config_normalization() -> None:
    defaults = DEFAULT_CONFIG["synthesis"]
    assert normalize_config({"provider": "x"})["synthesis"] == defaults
    synthesis = normalize_config(
        {"synthesis": {"target_words": "8000", "grouping": {"prompt": " p ", "model_preset_id": "4"}, "plan": "x"}}
    )["synthesis"]
    assert synthesis["target_words"] == 8000
    assert synthesis["grouping"] == {"prompt": " p ", "model_preset_id": 4, "max_tokens": 32000}
    assert synthesis["plan"] == defaults["plan"]


def test_startup_migration_adds_the_booklet_type(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE booklet (id INTEGER PRIMARY KEY, title VARCHAR NOT NULL)"))
        conn.execute(text("INSERT INTO booklet (title) VALUES ('B')"))
    monkeypatch.setattr(database, "engine", engine)
    database._ensure_booklet_type()
    database._ensure_booklet_type()  # idempotent
    assert "booklet_type" in {column["name"] for column in inspect(engine).get_columns("booklet")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT booklet_type FROM booklet")).scalar() == "collection"
