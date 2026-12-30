"""Tests of the worker: task queues, dispatch and processing of tasks, estimated costs."""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path
from types import SimpleNamespace


def _import_with_stubs(monkeypatch, module_name):
    """Import app.tasks.<module_name> (worker, handlers or costs) with stubbed models and services."""
    # Ensure backend root is importable as top-level modules.
    backend_root = str(Path(__file__).resolve().parent.parent)
    if backend_root not in sys.path:
        sys.path.insert(0, backend_root)

    fake_database = types.ModuleType("app.core.database")
    fake_database.engine = object()
    fake_database.run_startup_migrations = lambda: None
    monkeypatch.setitem(sys.modules, "app.core.database", fake_database)

    fake_models = types.ModuleType("app.models")
    fake_models.ModelPreset = type("ModelPreset", (), {})
    fake_models.Task = type("Task", (), {})
    fake_models.TASK_ORIGIN_LESSON = "lesson"
    fake_models.TASK_ORIGIN_BOOKLET = "booklet"
    monkeypatch.setitem(sys.modules, "app.models", fake_models)

    fake_models_lesson = types.ModuleType("app.models.lesson")
    fake_models_lesson.Lesson = type("Lesson", (), {})
    monkeypatch.setitem(sys.modules, "app.models.lesson", fake_models_lesson)

    fake_services = types.ModuleType("app.services")
    fake_services.__path__ = []
    for name in (
        "correct_transcript",
        "edit_transcript",
        "extract_sources",
        "generate_brief",
        "generate_summary",
        "transcribe_lesson",
        "transcribe_lesson_multimodal",
        "verify_lesson_sources",
    ):
        setattr(fake_services, name, lambda **_kwargs: True)
    fake_services.is_multimodal_transcription_enabled = lambda *_args, **_kwargs: False
    fake_services.correction_skip_reason = lambda _lesson: None
    fake_services.SourceExtractionTruncatedError = type("SourceExtractionTruncatedError", (Exception,), {})
    monkeypatch.setitem(sys.modules, "app.services", fake_services)

    fake_lessons_service = types.ModuleType("app.services.lessons")
    fake_lessons_service.set_lesson_step_status = lambda **_kwargs: None
    fake_services.lessons = fake_lessons_service
    monkeypatch.setitem(sys.modules, "app.services.lessons", fake_lessons_service)

    fake_glossary_completion = types.ModuleType("app.services.glossary.completion")
    fake_glossary_completion.GLOSSARY_TASK_TYPE = "glossary_completion"
    fake_glossary_completion.complete_glossary_entries = lambda **_kwargs: {}
    monkeypatch.setitem(sys.modules, "app.services.glossary.completion", fake_glossary_completion)

    fake_lesson_ideas = types.ModuleType("app.services.lesson_ideas")
    fake_lesson_ideas.IDEAS_TASK_TYPE = "ideas"
    fake_lesson_ideas.extract_lesson_ideas = lambda **_kwargs: {}
    monkeypatch.setitem(sys.modules, "app.services.lesson_ideas", fake_lesson_ideas)

    fake_synthesis = types.ModuleType("app.services.synthesis.planning")
    fake_synthesis.SYNTHESIS_TASK_TYPES = frozenset({"synthesis_group", "synthesis_plan", "synthesis_write"})
    fake_synthesis.WRITE_TASK_TYPE = "synthesis_write"
    fake_synthesis.run_synthesis_task = lambda **_kwargs: {}
    monkeypatch.setitem(sys.modules, "app.services.synthesis.planning", fake_synthesis)
    fake_writing = types.ModuleType("app.services.synthesis.writing")
    fake_writing.run_writing_task = lambda **_kwargs: {}
    monkeypatch.setitem(sys.modules, "app.services.synthesis.writing", fake_writing)

    fake_llm_utils = types.ModuleType("app.services.shared.llm_utils")
    fake_llm_utils.get_token_usage_tracker = lambda: {}
    fake_llm_utils.reset_token_usage_tracker = lambda: None
    monkeypatch.setitem(sys.modules, "app.services.shared.llm_utils", fake_llm_utils)

    fake_rag_embeddings = types.ModuleType("app.services.rag_embeddings")
    fake_rag_embeddings.rebuild_stale_rag_embeddings = lambda _session, **_kwargs: {}
    monkeypatch.setitem(sys.modules, "app.services.rag_embeddings", fake_rag_embeddings)

    fake_memory_usage = types.ModuleType("app.utils.memory_usage")
    fake_memory_usage.format_memory_mb = lambda _value: "0 MB"
    fake_memory_usage.get_rss_memory_mb = lambda: 0.0
    monkeypatch.setitem(sys.modules, "app.utils.memory_usage", fake_memory_usage)

    for module in ("worker", "handlers", "costs"):
        sys.modules.pop(f"app.tasks.{module}", None)
    return importlib.import_module(f"app.tasks.{module_name}")


def test_task_origin_routes_booklet_launches_separately(monkeypatch):
    worker = _import_with_stubs(monkeypatch, "worker")

    assert worker.task_origin(SimpleNamespace(parameters={"origin": "booklet", "use_flex": True})) == "booklet"
    assert worker.task_origin(SimpleNamespace(parameters={"origin": "lesson", "use_flex": True})) == "lesson"
    assert worker.task_origin(SimpleNamespace(parameters={"lesson_id": 1, "use_flex": False})) == "lesson"
    assert worker.task_origin(SimpleNamespace(parameters=None)) == "lesson"


def test_get_pending_task_keeps_lesson_queue_free_of_booklet_work(monkeypatch):
    worker = _import_with_stubs(monkeypatch, "worker")
    booklet_task = SimpleNamespace(
        id=2,
        parameters={"lesson_id": 4, "origin": "booklet", "booklet_id": 9, "use_flex": True},
    )
    lesson_task = SimpleNamespace(
        id=1,
        parameters={"lesson_id": 3, "origin": "lesson", "use_flex": False},
    )
    legacy_task = SimpleNamespace(id=3, parameters={"lesson_id": 5, "use_flex": True})

    class FakeQuery:
        def where(self, *_args, **_kwargs):
            return self

        def order_by(self, *_args, **_kwargs):
            return self

    class FakeSession:
        def exec(self, _statement):
            return iter([booklet_task, lesson_task, legacy_task])

    monkeypatch.setattr(worker, "select", lambda *_args, **_kwargs: FakeQuery())
    worker.Task.status = "status"
    worker.Task.created_at = "created_at"

    assert worker.get_pending_task(FakeSession(), origin="lesson").id == 1
    assert worker.get_pending_task(FakeSession(), origin="booklet").id == 2
    assert worker.get_pending_task(FakeSession()).id == 2


def test_task_worker_loop_polls_requested_origin_queue(monkeypatch):
    worker = _import_with_stubs(monkeypatch, "worker")
    task = SimpleNamespace(id=10, task_type="summary", parameters={"origin": "lesson"})
    calls = {"filters": [], "processed": []}

    class FakeSession:
        def __init__(self, _engine):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def fake_get_pending_task(_session, origin=None):
        calls["filters"].append(origin)
        return task

    def fake_process_task(_session, queued_task):
        calls["processed"].append(queued_task.id)
        worker.should_stop = True

    monkeypatch.setattr(worker, "Session", FakeSession)
    monkeypatch.setattr(worker, "get_pending_task", fake_get_pending_task)
    monkeypatch.setattr(worker, "process_task", fake_process_task)

    worker.should_stop = False
    try:
        worker.task_worker_loop("lesson-test", "lesson")
    finally:
        worker.should_stop = True

    assert calls == {"filters": ["lesson"], "processed": [10]}


def test_process_task_dispatches_summary_only(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    task = SimpleNamespace(id=1, task_type="summary", parameters={"lesson_id": 42})

    calls = {"summary": 0, "brief": 0, "status_updates": [], "lesson_statuses": []}

    monkeypatch.setattr(
        handlers,
        "update_task_status",
        lambda _session, _task, status, **_kwargs: calls["status_updates"].append(status),
    )
    monkeypatch.setattr(
        handlers,
        "set_lesson_process_status",
        lambda _session, lesson_id, status: calls["lesson_statuses"].append((lesson_id, status)),
    )
    monkeypatch.setattr(
        handlers,
        "process_summary_task",
        lambda _session, _task: calls.__setitem__("summary", calls["summary"] + 1),
    )
    monkeypatch.setattr(
        handlers,
        "process_brief_task",
        lambda _session, _task: calls.__setitem__("brief", calls["brief"] + 1),
    )

    handlers.process_task(SimpleNamespace(), task)

    assert calls["summary"] == 1
    assert calls["brief"] == 0
    assert calls["status_updates"] == ["running"]
    assert calls["lesson_statuses"] == [(42, "summary"), (42, None)]


def test_process_task_dispatches_brief_only(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    task = SimpleNamespace(id=2, task_type="brief", parameters={"lesson_id": 77})

    calls = {"summary": 0, "brief": 0, "status_updates": [], "lesson_statuses": []}

    monkeypatch.setattr(
        handlers,
        "update_task_status",
        lambda _session, _task, status, **_kwargs: calls["status_updates"].append(status),
    )
    monkeypatch.setattr(
        handlers,
        "set_lesson_process_status",
        lambda _session, lesson_id, status: calls["lesson_statuses"].append((lesson_id, status)),
    )
    monkeypatch.setattr(
        handlers,
        "process_summary_task",
        lambda _session, _task: calls.__setitem__("summary", calls["summary"] + 1),
    )
    monkeypatch.setattr(
        handlers,
        "process_brief_task",
        lambda _session, _task: calls.__setitem__("brief", calls["brief"] + 1),
    )

    handlers.process_task(SimpleNamespace(), task)

    assert calls["summary"] == 0
    assert calls["brief"] == 1
    assert calls["status_updates"] == ["running"]
    assert calls["lesson_statuses"] == [(77, "summary"), (77, None)]


def test_calculate_estimated_cost_applies_flex_ratio_only_when_confirmed(monkeypatch):
    costs = _import_with_stubs(monkeypatch, "costs")
    preset = SimpleNamespace(
        provider="openrouter",
        model_id="openai/gpt-5",
        cost_input_per_m_tokens=10.0,
        cost_output_per_m_tokens=20.0,
        flex_cost_ratio=0.5,
    )
    monkeypatch.setattr(
        costs,
        "_build_pricing_map",
        lambda _session: {("openrouter", "openai/gpt-5"): preset},
    )

    result = costs.calculate_estimated_cost(
        SimpleNamespace(),
        {
            "model_usage": {
                "openrouter::openai/gpt-5::flex": {
                    "provider": "openrouter",
                    "model": "openai/gpt-5",
                    "service_tier": "flex",
                    "input_tokens": 1_000_000,
                    "output_tokens": 1_000_000,
                    "total_tokens": 2_000_000,
                },
                "openrouter::openai/gpt-5::default": {
                    "provider": "openrouter",
                    "model": "openai/gpt-5",
                    "service_tier": "default",
                    "input_tokens": 1_000_000,
                    "output_tokens": 0,
                    "total_tokens": 1_000_000,
                },
            }
        },
    )

    assert result["estimated_cost_usd"] == 25.0
    flex_row = result["estimated_cost_breakdown"][0]
    default_row = result["estimated_cost_breakdown"][1]
    assert flex_row["flex_used"] is True
    assert flex_row["base_estimated_cost_usd"] == 30.0
    assert flex_row["estimated_cost_usd"] == 15.0
    assert default_row["flex_used"] is False
    assert default_row["estimated_cost_usd"] == 10.0


def _status_recorder(handlers, monkeypatch):
    updates = []

    def fake_update_task_status(_session, task, status, **kwargs):
        task.status = status
        updates.append((status, kwargs))

    monkeypatch.setattr(handlers, "update_task_status", fake_update_task_status)
    monkeypatch.setattr(handlers, "build_llm_result", lambda _session, payload, _usage: payload)
    return updates


class _FakeSession:
    def __init__(self, lesson=None):
        self.lesson = lesson
        self.rolled_back = False

    def get(self, _model, _id):
        return self.lesson

    def rollback(self):
        self.rolled_back = True


def test_transcription_dispatches_to_multimodal_when_configured(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)
    calls = {}

    def fake_multimodal(**kwargs):
        calls.update(kwargs)
        return {"chunks": 3}

    checked = {}
    monkeypatch.setattr(
        handlers, "is_multimodal_transcription_enabled", lambda **kwargs: checked.update(kwargs) or True
    )
    monkeypatch.setattr(handlers, "transcribe_lesson_multimodal", fake_multimodal)
    monkeypatch.setattr(handlers, "transcribe_lesson", lambda **_kwargs: (_ for _ in ()).throw(AssertionError("ASR used")))

    task = SimpleNamespace(
        id=1, parameters={"lesson_id": 7, "max_concurrency": 4, "prompt_type": "Gemini"}, status="running"
    )
    handlers.process_transcription_task(_FakeSession(), task)

    assert checked == {"prompt_type": "Gemini"}
    assert calls["lesson_id"] == 7 and calls["max_concurrency"] == 4
    assert calls["prompt_type"] == "Gemini"
    status, kwargs = updates[-1]
    assert status == "completed"
    assert kwargs["result"]["chunks"] == 3


def test_asr_transcription_receives_selected_configuration(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)
    calls = {}

    def fake_asr(**kwargs):
        calls.update(kwargs)
        return True

    monkeypatch.setattr(handlers, "is_multimodal_transcription_enabled", lambda **_kwargs: False)
    monkeypatch.setattr(handlers, "transcribe_lesson", fake_asr)

    task = SimpleNamespace(id=1, parameters={"lesson_id": 7, "prompt_type": "Nova 2"}, status="running")
    handlers.process_transcription_task(_FakeSession(), task)

    assert calls["prompt_type"] == "Nova 2"
    status, kwargs = updates[-1]
    assert status == "completed"
    assert kwargs["result"]["prompt_type"] == "Nova 2"


def test_multimodal_transcription_failure_fails_task_with_reason(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)

    def boom(**_kwargs):
        raise RuntimeError("no preset")

    monkeypatch.setattr(handlers, "is_multimodal_transcription_enabled", lambda **_kwargs: True)
    monkeypatch.setattr(handlers, "transcribe_lesson_multimodal", boom)

    session = _FakeSession()
    handlers.process_transcription_task(session, SimpleNamespace(id=1, parameters={"lesson_id": 7}, status="running"))

    status, kwargs = updates[-1]
    assert status == "failed"
    assert "no preset" in kwargs["error"]
    assert session.rolled_back


def test_correction_is_skipped_after_multimodal_transcription_without_correction(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)
    monkeypatch.setattr(handlers, "correction_skip_reason", lambda lesson: "skipped" if lesson else None)
    monkeypatch.setattr(handlers, "correct_transcript", lambda **_kwargs: (_ for _ in ()).throw(AssertionError("ran")))

    task = SimpleNamespace(id=2, parameters={"lesson_id": 7}, status="running")
    handlers.process_correction_task(_FakeSession(lesson=object()), task)

    status, kwargs = updates[-1]
    assert status == "completed"
    assert kwargs["result"]["skipped"] is True


def test_forced_correction_runs_even_after_multimodal_transcription(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)
    ran = []
    monkeypatch.setattr(handlers, "correction_skip_reason", lambda _lesson: "skipped")
    monkeypatch.setattr(handlers, "correct_transcript", lambda **kwargs: ran.append(kwargs) or True)

    task = SimpleNamespace(id=3, parameters={"lesson_id": 7, "force": True}, status="running")
    handlers.process_correction_task(_FakeSession(lesson=object()), task)

    assert ran and updates[-1][0] == "completed"
    assert "skipped" not in updates[-1][1]["result"]


def test_truncated_source_extraction_fails_task_with_reason(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)

    def truncated(**_kwargs):
        raise handlers.SourceExtractionTruncatedError("output truncated at the max_tokens limit")

    monkeypatch.setattr(handlers, "extract_sources", truncated)
    handlers.process_extraction_task(_FakeSession(), SimpleNamespace(id=3, parameters={"lesson_id": 7}, status="running"))

    status, kwargs = updates[-1]
    assert status == "failed"
    assert "max_tokens" in kwargs["error"]


def test_process_task_dispatches_ideas(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)
    calls = {}
    monkeypatch.setattr(handlers, "set_lesson_process_status", lambda *_args: None)
    monkeypatch.setattr(handlers, "extract_lesson_ideas", lambda **kwargs: calls.update(kwargs) or {"ideas": 12})

    task = SimpleNamespace(
        id=4, task_type="ideas", parameters={"lesson_id": 7, "prompt_type": "Court", "use_flex": True}
    )
    handlers.process_task(_FakeSession(), task)

    assert calls["lesson_id"] == 7 and calls["prompt_type"] == "Court" and calls["use_flex"] is True
    assert [status for status, _ in updates] == ["running", "completed"]
    assert updates[-1][1]["result"]["ideas"] == 12


def test_process_task_dispatches_synthesis_steps(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)
    calls = {}
    monkeypatch.setattr(handlers, "run_synthesis_task", lambda **kwargs: calls.update(kwargs) or {"groups": 9})

    task = SimpleNamespace(
        id=6, task_type="synthesis_group", parameters={"booklet_id": 3, "origin": "booklet"}, created_by_id="u"
    )
    handlers.process_task(_FakeSession(), task)

    assert (calls["task_type"], calls["parameters"]["booklet_id"], calls["created_by_id"]) == ("synthesis_group", 3, "u")
    assert [status for status, _ in updates] == ["running", "completed"]
    assert updates[-1][1]["result"]["groups"] == 9


def test_process_task_dispatches_the_writing_of_a_synthesis(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)
    monkeypatch.setattr(handlers, "run_writing_task", lambda **kwargs: {"received": kwargs["parameters"]})

    parameters = {"booklet_id": 3, "version_id": 4, "origin": "booklet"}
    task = SimpleNamespace(id=7, task_type="synthesis_write", parameters=parameters, created_by_id="u")
    handlers.process_task(_FakeSession(), task)

    assert [status for status, _ in updates] == ["running", "completed"]
    assert updates[-1][1]["result"]["received"] == parameters


def test_ideas_failure_fails_task_with_reason(monkeypatch):
    handlers = _import_with_stubs(monkeypatch, "handlers")
    updates = _status_recorder(handlers, monkeypatch)
    monkeypatch.setattr(handlers, "set_lesson_process_status", lambda *_args: None)

    def boom(**_kwargs):
        raise RuntimeError("no edited text")

    monkeypatch.setattr(handlers, "extract_lesson_ideas", boom)
    handlers.process_task(_FakeSession(), SimpleNamespace(id=5, task_type="ideas", parameters={"lesson_id": 7}))

    status, kwargs = updates[-1]
    assert status == "failed" and "no edited text" in kwargs["error"]


def _run_summary_with_steps(monkeypatch, handler):
    """Process a summary task and return the step statuses set on the lesson."""
    handlers = _import_with_stubs(monkeypatch, "handlers")
    _status_recorder(handlers, monkeypatch)
    steps = []
    monkeypatch.setattr(handlers, "set_lesson_process_status", lambda *_args: None)
    monkeypatch.setattr(
        handlers.lesson_service,
        "set_lesson_step_status",
        lambda **kwargs: steps.append((kwargs["lesson_id"], kwargs["step"], kwargs["status"])),
    )
    monkeypatch.setattr(handlers, "generate_summary", handler)
    handlers.process_task(_FakeSession(), SimpleNamespace(id=8, task_type="summary", parameters={"lesson_id": 7}))
    return steps


def test_lesson_step_is_to_review_after_a_completed_task(monkeypatch):
    assert _run_summary_with_steps(monkeypatch, lambda **_kwargs: True) == [(7, "summary", "to_review")]


def test_lesson_step_is_failed_after_an_error(monkeypatch):
    def boom(**_kwargs):
        raise RuntimeError("LLM error")

    assert _run_summary_with_steps(monkeypatch, boom) == [(7, "summary", "failed")]


def test_stale_running_tasks_are_failed_and_release_their_lesson(monkeypatch):
    worker = _import_with_stubs(monkeypatch, "worker")
    task = SimpleNamespace(id=9, parameters={"lesson_id": 7})
    updates, released = [], []

    class FakeQuery:
        def where(self, *_args):
            return self

        def order_by(self, *_args):
            return self

    class FakeSession:
        def exec(self, _statement):
            return SimpleNamespace(all=lambda: [task])

    monkeypatch.setattr(worker, "select", lambda *_args: FakeQuery())
    worker.Task.status = "status"
    worker.Task.created_at = "created_at"
    monkeypatch.setattr(worker, "update_task_status", lambda _s, t, status, **_k: updates.append((t.id, status)))
    monkeypatch.setattr(worker, "set_lesson_process_status", lambda _s, lesson_id, status: released.append((lesson_id, status)))

    worker.fail_stale_running_tasks(FakeSession())

    assert updates == [(9, "failed")]
    assert released == [(7, None)]
