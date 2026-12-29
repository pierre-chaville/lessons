"""Background task worker that processes tasks from the database"""

import gc
import signal
import sys
import threading
import time
from datetime import datetime
from sqlmodel import Session, select
from app.core.database import engine, run_startup_migrations
from app.models import TASK_ORIGIN_BOOKLET, TASK_ORIGIN_LESSON, ModelPreset, Task
from app.models.lesson import Lesson
from app.services import (
    SourceExtractionTruncatedError,
    correct_transcript,
    correction_skip_reason,
    edit_transcript,
    extract_sources,
    generate_brief,
    generate_summary,
    is_multimodal_transcription_enabled,
    transcribe_lesson,
    transcribe_lesson_multimodal,
    verify_lesson_sources,
)
from app.services import lessons as lesson_service
from app.services.glossary_completion import GLOSSARY_TASK_TYPE, complete_glossary_entries
from app.services.lesson_ideas import IDEAS_TASK_TYPE, extract_lesson_ideas
from app.services.synthesis import SYNTHESIS_TASK_TYPES, WRITE_TASK_TYPE, run_synthesis_task
from app.services.synthesis_writing import run_writing_task
from app.services.llm_utils import get_token_usage_tracker, reset_token_usage_tracker
from app.services.rag_embeddings import rebuild_stale_rag_embeddings
from app.utils.memory_usage import format_memory_mb, get_rss_memory_mb
import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Global flag for graceful shutdown — set to True from outside to stop the loop.
should_stop = False

# Map task types to lesson process_status values
TASK_TYPE_TO_PROCESS_STATUS = {
    "transcription": "transcript",
    "correction": "transcript",
    "edition": "edition",
    "extraction": "sources_extraction",
    "sources": "sources_checking",
    "summary": "summary",
    "brief": "summary",
    IDEAS_TASK_TYPE: "ideas",
}
TASK_TYPE_TO_WORKFLOW_STEP = {
    "transcription": "transcription",
    "correction": "edited",
    "edition": "edited",
    "extraction": "sources",
    "sources": "sources",
    "summary": "summary",
    "brief": "brief",
}
LLM_TASK_TYPES = {
    "correction",
    "edition",
    "summary",
    "brief",
    "extraction",
    "sources",
    GLOSSARY_TASK_TYPE,
    IDEAS_TASK_TYPE,
    *SYNTHESIS_TASK_TYPES,
}
TASK_POLL_SLEEP_SECONDS = 5
RAG_EMBEDDING_REFRESH_INTERVAL_SECONDS = 15 * 60
RAG_EMBEDDING_REFRESH_SLEEP_SECONDS = 5
RAG_EMBEDDING_REFRESH_STALE_LESSON_LIMIT = 10


def _build_pricing_map(session: Session) -> dict[tuple[str, str], ModelPreset]:
    presets = list(session.exec(select(ModelPreset)).all())
    pricing_map: dict[tuple[str, str], ModelPreset] = {}
    for preset in presets:
        provider_key = (preset.provider or "").strip().lower()
        model_key = (preset.model_id or "").strip()
        if provider_key and model_key:
            pricing_map[(provider_key, model_key)] = preset
    return pricing_map


def _calculate_estimated_cost(
    session: Session,
    token_usage: dict | None,
) -> dict:
    token_usage = token_usage or {}
    model_usage = token_usage.get("model_usage")
    if not isinstance(model_usage, dict) or not model_usage:
        return {
            "estimated_cost_usd": 0.0,
            "estimated_cost_breakdown": [],
            "unpriced_models": [],
        }

    pricing_map = _build_pricing_map(session)
    total_cost = 0.0
    breakdown = []
    unpriced_models = []

    for usage in model_usage.values():
        if not isinstance(usage, dict):
            continue

        provider = (usage.get("provider") or "").strip()
        model = (usage.get("model") or "").strip()
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or output_tokens)
        total_tokens = int(usage.get("total_tokens") or (input_tokens + output_tokens))
        service_tier = (usage.get("service_tier") or "").strip().lower() or None
        service_tier_source = (usage.get("service_tier_source") or "").strip().lower() or None
        flex_used = service_tier == "flex" or bool(usage.get("flex_used", False))

        if not provider or not model:
            continue

        preset = pricing_map.get((provider.lower(), model))
        if not preset:
            unpriced_models.append({"provider": provider, "model": model})
            continue

        input_cost = (input_tokens / 1_000_000) * float(preset.cost_input_per_m_tokens or 0.0)
        output_cost = (output_tokens / 1_000_000) * float(preset.cost_output_per_m_tokens or 0.0)
        base_model_cost = input_cost + output_cost
        flex_cost_ratio = (
            float(preset.flex_cost_ratio)
            if getattr(preset, "flex_cost_ratio", None) is not None
            else 0.5
        )
        applied_cost_ratio = flex_cost_ratio if flex_used else 1.0
        model_cost = base_model_cost * applied_cost_ratio
        total_cost += model_cost

        breakdown.append(
            {
                "provider": provider,
                "model": model,
                "service_tier": service_tier,
                "service_tier_source": service_tier_source,
                "flex_used": flex_used,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
                "cost_input_per_m_tokens": float(preset.cost_input_per_m_tokens or 0.0),
                "cost_output_per_m_tokens": float(preset.cost_output_per_m_tokens or 0.0),
                "flex_cost_ratio": flex_cost_ratio,
                "applied_cost_ratio": applied_cost_ratio,
                "base_estimated_cost_usd": round(base_model_cost, 8),
                "estimated_cost_usd": round(model_cost, 8),
            }
        )

    return {
        "estimated_cost_usd": round(total_cost, 8),
        "estimated_cost_breakdown": breakdown,
        "unpriced_models": unpriced_models,
    }


def _build_llm_result(session: Session, payload: dict, token_usage: dict | None) -> dict:
    usage = token_usage or {}
    pricing = _calculate_estimated_cost(session, usage)
    payload["token_usage"] = usage
    payload["estimated_cost_usd"] = pricing["estimated_cost_usd"]
    payload["estimated_cost_breakdown"] = pricing["estimated_cost_breakdown"]
    if pricing["unpriced_models"]:
        payload["unpriced_models"] = pricing["unpriced_models"]
    return payload


def set_lesson_process_status(session: Session, lesson_id: int, status: str | None):
    """Set the process_status on a lesson."""
    lesson = session.get(Lesson, lesson_id)
    if lesson:
        lesson.process_status = status
        session.add(lesson)
        session.commit()
        session.refresh(lesson)


def task_origin(task: Task) -> str:
    """Return the launch origin that selects this task's worker queue.

    Tasks without an origin stay on the lesson queue. That covers lesson-page
    launches and any tasks created before booklet launches were tagged.
    """
    params = task.parameters or {}
    if not isinstance(params, dict):
        return TASK_ORIGIN_LESSON
    if params.get("origin") == TASK_ORIGIN_BOOKLET:
        return TASK_ORIGIN_BOOKLET
    return TASK_ORIGIN_LESSON


def get_pending_task(session: Session, origin: str | None = None) -> Task | None:
    """Get the oldest pending task, optionally scoped to a launch origin."""
    statement = select(Task).where(Task.status == "pending").order_by(Task.created_at)
    pending_tasks = session.exec(statement)
    for task in pending_tasks:
        if origin is None or task_origin(task) == origin:
            return task
    return None


def fail_stale_running_tasks(session: Session):
    """Fail tasks left as running from a previous crashed/stopped worker."""
    statement = select(Task).where(Task.status == "running").order_by(Task.created_at)
    stale_tasks = list(session.exec(statement).all())

    if not stale_tasks:
        return

    logger.warning(
        "Found %s stale running task(s) on startup; marking them as failed",
        len(stale_tasks),
    )

    for task in stale_tasks:
        update_task_status(
            session,
            task,
            "failed",
            error=(
                "Task was left in running state after worker restart. "
                "It likely failed unexpectedly (e.g., process crash/OOM)."
            ),
        )

        params = task.parameters or {}
        lesson_id = params.get("lesson_id")
        if lesson_id:
            set_lesson_process_status(session, lesson_id, None)


def update_task_status(session: Session, task: Task, status: str, **kwargs):
    """Update task status and other fields"""
    task.status = status

    if status == "running" and not task.start_date:
        task.start_date = datetime.utcnow()

    if status in ["completed", "failed"] and not task.end_date:
        task.end_date = datetime.utcnow()
        if task.start_date:
            duration = (task.end_date - task.start_date).total_seconds()
            task.duration = duration

    # Update additional fields
    for key, value in kwargs.items():
        setattr(task, key, value)

    session.add(task)
    session.commit()
    session.refresh(task)
    logger.info(f"Task {task.id} status updated to: {status}")


def process_transcription_task(session: Session, task: Task):
    """Process a transcription task"""
    logger.info(f"Processing transcription task {task.id}")

    try:
        # Get parameters from task
        params = task.parameters or {}
        lesson_id = params.get("lesson_id")

        if not lesson_id:
            raise ValueError("lesson_id is required in task parameters")

        prompt_type = params.get("prompt_type")
        if is_multimodal_transcription_enabled(prompt_type=prompt_type):
            process_multimodal_transcription_task(session, task, lesson_id)
            return

        # Run transcription
        success = transcribe_lesson(lesson_id=lesson_id, session=session, prompt_type=prompt_type)

        if success:
            update_task_status(
                session,
                task,
                "completed",
                result={
                    "message": "Transcription completed successfully",
                    "lesson_id": lesson_id,
                    "prompt_type": prompt_type,
                },
            )
        else:
            update_task_status(session, task, "failed", error="Transcription failed")

    except Exception as e:
        logger.error(f"Error in transcription task: {e}", exc_info=True)
        raise


def process_multimodal_transcription_task(session: Session, task: Task, lesson_id: int):
    """Transcribe with the multimodal configuration selected for the task (Preferences > Transcription)."""
    params = task.parameters or {}
    max_concurrency = int(params.get("max_concurrency") or 10)
    use_flex = bool(params.get("use_flex", False))
    reset_token_usage_tracker()
    try:
        report = transcribe_lesson_multimodal(
            lesson_id=lesson_id,
            session=session,
            max_concurrency=max_concurrency,
            use_flex=use_flex,
            prompt_type=params.get("prompt_type"),
        )
    except Exception as e:
        logger.error(f"Multimodal transcription failed for lesson {lesson_id}: {e}", exc_info=True)
        session.rollback()
        update_task_status(
            session,
            task,
            "failed",
            error=f"Multimodal transcription failed: {e}",
            result=_build_llm_result(session, {"mode": "multimodal"}, get_token_usage_tracker()),
        )
        return
    update_task_status(
        session,
        task,
        "completed",
        result=_build_llm_result(
            session,
            {
                "message": "Multimodal transcription completed successfully",
                "lesson_id": lesson_id,
                "max_concurrency": max_concurrency,
                "use_flex": use_flex,
                **report,
            },
            get_token_usage_tracker(),
        ),
    )


def process_correction_task(session: Session, task: Task):
    """Process a correction task"""
    logger.info(f"Processing correction task {task.id}")

    try:
        # Get parameters from task
        params = task.parameters or {}
        lesson_id = params.get("lesson_id")
        segments_per_group = params.get("segments_per_group", 10)
        max_concurrency = params.get("max_concurrency", 10)
        prompt_type = params.get("prompt_type")
        use_flex = bool(params.get("use_flex", False))

        if not lesson_id:
            raise ValueError("lesson_id is required in task parameters")

        # A multimodal transcript configured "without correction" needs none,
        # unless the task explicitly forces it.
        skip_reason = (
            None if params.get("force") else correction_skip_reason(session.get(Lesson, lesson_id))
        )
        if skip_reason:
            logger.info("Lesson %s: %s", lesson_id, skip_reason)
            update_task_status(
                session,
                task,
                "completed",
                result={"message": skip_reason, "lesson_id": lesson_id, "skipped": True},
            )
            return

        reset_token_usage_tracker()
        # Run correction
        success = correct_transcript(
            lesson_id=lesson_id,
            segments_per_group=segments_per_group,
            max_concurrency=max_concurrency,
            prompt_type=prompt_type,
            use_flex=use_flex,
            session=session,
        )

        if success:
            token_usage = get_token_usage_tracker()
            update_task_status(
                session,
                task,
                "completed",
                result=_build_llm_result(
                    session,
                    {
                        "message": "Correction completed successfully",
                        "lesson_id": lesson_id,
                        "segments_per_group": segments_per_group,
                        "max_concurrency": max_concurrency,
                        "use_flex": use_flex,
                    },
                    token_usage,
                ),
            )
        else:
            update_task_status(
                session,
                task,
                "failed",
                error="Correction failed",
                result=_build_llm_result(session, {}, get_token_usage_tracker()),
            )

    except Exception as e:
        logger.error(f"Error in correction task: {e}", exc_info=True)
        raise


def process_edition_task(session: Session, task: Task):
    """Process an edition task"""
    logger.info(f"Processing edition task {task.id}")

    try:
        # Get parameters from task
        params = task.parameters or {}
        lesson_id = params.get("lesson_id")
        words_per_group = params.get("words_per_group")
        if words_per_group is None:
            words_per_group = params.get("segments_per_group", 1000)
        max_concurrency = params.get("max_concurrency", 10)
        prompt_type = params.get("prompt_type")
        use_flex = bool(params.get("use_flex", False))

        if not lesson_id:
            raise ValueError("lesson_id is required in task parameters")

        reset_token_usage_tracker()
        # Run edition (rewrite text without sources)
        logger.info(f"Editing transcript for lesson {lesson_id}")
        success = edit_transcript(
            lesson_id=lesson_id,
            words_per_group=words_per_group,
            max_concurrency=max_concurrency,
            prompt_type=prompt_type,
            use_flex=use_flex,
            session=session,
        )

        if not success:
            update_task_status(
                session,
                task,
                "failed",
                error="Edition failed",
                result=_build_llm_result(session, {}, get_token_usage_tracker()),
            )
            return

        update_task_status(
            session,
            task,
            "completed",
            result=_build_llm_result(
                session,
                {
                    "message": "Edition completed successfully",
                    "lesson_id": lesson_id,
                    "words_per_group": words_per_group,
                    "max_concurrency": max_concurrency,
                    "use_flex": use_flex,
                },
                get_token_usage_tracker(),
            ),
        )

    except Exception as e:
        logger.error(f"Error in edition task: {e}", exc_info=True)
        raise


def process_summary_task(session: Session, task: Task):
    """Process a summary generation task"""
    logger.info(f"Processing summary task {task.id}")

    try:
        # Get parameters from task
        params = task.parameters or {}
        lesson_id = params.get("lesson_id")
        prompt_type = params.get("prompt_type")  # Get the prompt type from parameters
        use_flex = bool(params.get("use_flex", False))

        if not lesson_id:
            raise ValueError("lesson_id is required in task parameters")

        reset_token_usage_tracker()
        # Generate summary
        success = generate_summary(
            lesson_id=lesson_id,
            prompt_type=prompt_type,
            use_flex=use_flex,
            session=session,
        )

        if success:
            update_task_status(
                session,
                task,
                "completed",
                result=_build_llm_result(
                    session,
                    {
                        "message": "Summary generated successfully",
                        "lesson_id": lesson_id,
                        "prompt_type": prompt_type,
                        "use_flex": use_flex,
                    },
                    get_token_usage_tracker(),
                ),
            )
        else:
            update_task_status(
                session,
                task,
                "failed",
                error="Summary generation failed",
                result=_build_llm_result(session, {}, get_token_usage_tracker()),
            )

    except Exception as e:
        logger.error(f"Error in summary task: {e}", exc_info=True)
        raise


def process_brief_task(session: Session, task: Task):
    """Process a brief generation task"""
    logger.info(f"Processing brief task {task.id}")

    try:
        params = task.parameters or {}
        lesson_id = params.get("lesson_id")
        use_flex = bool(params.get("use_flex", False))

        if not lesson_id:
            raise ValueError("lesson_id is required in task parameters")

        reset_token_usage_tracker()
        success = generate_brief(
            lesson_id=lesson_id,
            use_flex=use_flex,
            session=session,
        )

        if success:
            update_task_status(
                session,
                task,
                "completed",
                result=_build_llm_result(
                    session,
                    {
                        "message": "Brief generated successfully",
                        "lesson_id": lesson_id,
                        "use_flex": use_flex,
                    },
                    get_token_usage_tracker(),
                ),
            )
        else:
            update_task_status(
                session,
                task,
                "failed",
                error="Brief generation failed",
                result=_build_llm_result(session, {}, get_token_usage_tracker()),
            )

    except Exception as e:
        logger.error(f"Error in brief task: {e}", exc_info=True)
        raise


def process_extraction_task(session: Session, task: Task):
    """Process a source extraction task"""
    logger.info(f"Processing extraction task {task.id}")

    try:
        params = task.parameters or {}
        lesson_id = params.get("lesson_id")
        max_concurrency = params.get("max_concurrency", 10)
        prompt_type = params.get("prompt_type")
        use_flex = bool(params.get("use_flex", False))

        if not lesson_id:
            raise ValueError("lesson_id is required in task parameters")

        reset_token_usage_tracker()
        try:
            success = extract_sources(
                lesson_id=lesson_id,
                max_concurrency=max_concurrency,
                prompt_type=prompt_type,
                use_flex=use_flex,
                session=session,
            )
        except SourceExtractionTruncatedError as e:
            update_task_status(
                session,
                task,
                "failed",
                error=str(e),
                result=_build_llm_result(session, {"lesson_id": lesson_id}, get_token_usage_tracker()),
            )
            return

        if success:
            update_task_status(
                session,
                task,
                "completed",
                result=_build_llm_result(
                    session,
                    {
                        "message": "Source extraction completed successfully",
                        "lesson_id": lesson_id,
                        "max_concurrency": max_concurrency,
                        "use_flex": use_flex,
                    },
                    get_token_usage_tracker(),
                ),
            )
        else:
            update_task_status(
                session,
                task,
                "failed",
                error="Source extraction failed",
                result=_build_llm_result(session, {}, get_token_usage_tracker()),
            )

    except Exception as e:
        logger.error(f"Error in extraction task: {e}", exc_info=True)
        raise


def process_sources_task(session: Session, task: Task):
    """Process a source verification task"""
    logger.info(f"Processing sources task {task.id}")

    try:
        # Get parameters from task
        params = task.parameters or {}
        lesson_id = params.get("lesson_id")
        prompt_type = params.get("prompt_type")
        use_flex = bool(params.get("use_flex", False))

        if not lesson_id:
            raise ValueError("lesson_id is required in task parameters")

        reset_token_usage_tracker()
        # Verify sources
        success = verify_lesson_sources(
            lesson_id=lesson_id,
            prompt_type=prompt_type,
            use_flex=use_flex,
            session=session,
        )

        if success:
            update_task_status(
                session,
                task,
                "completed",
                result=_build_llm_result(
                    session,
                    {
                        "message": "Source verification completed successfully",
                        "lesson_id": lesson_id,
                        "use_flex": use_flex,
                    },
                    get_token_usage_tracker(),
                ),
            )
        else:
            update_task_status(
                session,
                task,
                "failed",
                error="Source verification failed",
                result=_build_llm_result(session, {}, get_token_usage_tracker()),
            )

    except Exception as e:
        logger.error(f"Error in sources task: {e}", exc_info=True)
        raise


def process_ideas_task(session: Session, task: Task):
    """Extract the ideas of a lesson; errors are reported by process_task."""
    logger.info(f"Processing ideas task {task.id}")

    params = task.parameters or {}
    lesson_id = params.get("lesson_id")
    prompt_type = params.get("prompt_type")
    use_flex = bool(params.get("use_flex", False))
    reset_token_usage_tracker()
    if not lesson_id:
        raise ValueError("lesson_id is required in task parameters")

    report = extract_lesson_ideas(
        session=session, lesson_id=lesson_id, prompt_type=prompt_type, use_flex=use_flex
    )
    update_task_status(
        session,
        task,
        "completed",
        result=_build_llm_result(
            session,
            {
                "message": "Ideas extracted successfully",
                "lesson_id": lesson_id,
                "prompt_type": prompt_type,
                "use_flex": use_flex,
                **report,
            },
            get_token_usage_tracker(),
        ),
    )


def process_synthesis_task(session: Session, task: Task):
    """Run a synthesis step of a booklet; errors are reported by process_task."""
    logger.info(f"Processing {task.task_type} task {task.id}")

    params = task.parameters or {}
    reset_token_usage_tracker()
    if task.task_type == WRITE_TASK_TYPE:
        report = run_writing_task(session=session, parameters=params)
    else:
        report = run_synthesis_task(
            session=session, task_type=task.task_type, parameters=params, created_by_id=task.created_by_id
        )
    update_task_status(
        session,
        task,
        "completed",
        result=_build_llm_result(
            session,
            {
                "message": "Synthesis step completed successfully",
                "booklet_id": params.get("booklet_id"),
                "use_flex": bool(params.get("use_flex", False)),
                **report,
            },
            get_token_usage_tracker(),
        ),
    )


def process_glossary_task(session: Session, task: Task):
    """Complete glossary entries without transliteration with the LLM."""
    logger.info(f"Processing glossary task {task.id}")

    params = task.parameters or {}
    use_flex = bool(params.get("use_flex", False))
    limit = params.get("limit")
    limit = int(limit) if limit is not None else None

    reset_token_usage_tracker()
    report = complete_glossary_entries(session=session, use_flex=use_flex, limit=limit)
    update_task_status(
        session,
        task,
        "completed",
        result=_build_llm_result(
            session,
            {
                "message": "Glossary completion finished",
                "use_flex": use_flex,
                **report,
            },
            get_token_usage_tracker(),
        ),
    )


def process_task(session: Session, task: Task):
    """Process a task based on its type"""
    # Resolve lesson_id so we can update process_status on the lesson
    params = task.parameters or {}
    lesson_id = params.get("lesson_id")
    process_status = TASK_TYPE_TO_PROCESS_STATUS.get(task.task_type)
    mem_before_task = get_rss_memory_mb()
    logger.info(
        "Memory before task %s (%s): %s",
        task.id,
        task.task_type,
        format_memory_mb(mem_before_task),
    )

    try:
        # Update status to running
        update_task_status(session, task, "running")

        # Mark lesson as being processed
        if lesson_id and process_status:
            set_lesson_process_status(session, lesson_id, process_status)

        # Process based on task type
        if task.task_type == "transcription":
            process_transcription_task(session, task)
        elif task.task_type == "correction":
            process_correction_task(session, task)
        elif task.task_type == "edition":
            process_edition_task(session, task)
        elif task.task_type == "summary":
            process_summary_task(session, task)
        elif task.task_type == "brief":
            process_brief_task(session, task)
        elif task.task_type == "extraction":
            process_extraction_task(session, task)
        elif task.task_type == "sources":
            process_sources_task(session, task)
        elif task.task_type == IDEAS_TASK_TYPE:
            process_ideas_task(session, task)
        elif task.task_type in SYNTHESIS_TASK_TYPES:
            process_synthesis_task(session, task)
        elif task.task_type == GLOSSARY_TASK_TYPE:
            process_glossary_task(session, task)
        else:
            logger.warning(f"Unknown task type: {task.task_type}")
            update_task_status(
                session, task, "failed", error=f"Unknown task type: {task.task_type}"
            )

        step = TASK_TYPE_TO_WORKFLOW_STEP.get(task.task_type)
        task_status = getattr(task, "status", None)
        if lesson_id and step and task_status in {"completed", "failed"}:
            next_status = "to_review" if task_status == "completed" else "failed"
            try:
                lesson_service.set_lesson_step_status(
                    session=session,
                    lesson_id=lesson_id,
                    step=step,
                    status=next_status,
                    updated_by="worker",
                )
            except Exception as step_error:
                logger.warning(
                    "Failed to set step status to %s for lesson %s step %s: %s",
                    next_status,
                    lesson_id,
                    step,
                    step_error,
                )
    except Exception as e:
        logger.error(f"Error processing task {task.id}: {str(e)}", exc_info=True)
        step = TASK_TYPE_TO_WORKFLOW_STEP.get(task.task_type)
        if lesson_id and step:
            try:
                lesson_service.set_lesson_step_status(
                    session=session,
                    lesson_id=lesson_id,
                    step=step,
                    status="failed",
                    updated_by="worker",
                )
            except Exception as step_error:
                logger.warning(
                    "Failed to set step status to failed for lesson %s step %s: %s",
                    lesson_id,
                    step,
                    step_error,
                )
        extra_kwargs = {}
        if task.task_type in LLM_TASK_TYPES:
            extra_kwargs["result"] = _build_llm_result(
                session, {}, get_token_usage_tracker()
            )
        update_task_status(session, task, "failed", error=str(e), **extra_kwargs)
    finally:
        # Clear process_status on the lesson when done (success or failure)
        if lesson_id:
            set_lesson_process_status(session, lesson_id, None)
        gc.collect()
        mem_after_task = get_rss_memory_mb()
        delta_str = "n/a"
        if mem_before_task is not None and mem_after_task is not None:
            delta_str = f"{mem_after_task - mem_before_task:+.2f} MB"
        logger.info(
            "Memory after task %s (%s): %s (delta=%s)",
            task.id,
            task.task_type,
            format_memory_mb(mem_after_task),
            delta_str,
        )


def rag_embedding_refresh_loop():
    """Periodically refresh stale RAG embeddings in the worker process."""
    logger.info("RAG embedding refresh loop started")
    while not should_stop:
        mem_before_refresh = get_rss_memory_mb()
        try:
            with Session(engine) as session:
                logger.info(
                    "Starting periodic RAG embedding refresh (memory=%s)",
                    format_memory_mb(mem_before_refresh),
                )
                stats = rebuild_stale_rag_embeddings(
                    session,
                    limit=RAG_EMBEDDING_REFRESH_STALE_LESSON_LIMIT,
                )
                logger.info("RAG embedding refresh finished: %s", stats)
        except Exception as e:
            logger.error("Error in RAG embedding refresh loop: %s", str(e), exc_info=True)
        finally:
            gc.collect()
            mem_after_refresh = get_rss_memory_mb()
            delta_str = "n/a"
            if mem_before_refresh is not None and mem_after_refresh is not None:
                delta_str = f"{mem_after_refresh - mem_before_refresh:+.2f} MB"
            logger.info(
                "Memory after RAG embedding refresh: %s (delta=%s)",
                format_memory_mb(mem_after_refresh),
                delta_str,
            )

        slept = 0
        while slept < RAG_EMBEDDING_REFRESH_INTERVAL_SECONDS and not should_stop:
            time.sleep(RAG_EMBEDDING_REFRESH_SLEEP_SECONDS)
            slept += RAG_EMBEDDING_REFRESH_SLEEP_SECONDS

    logger.info("RAG embedding refresh loop stopped")


def task_worker_loop(worker_name: str, origin: str):
    """Poll and process one task queue serially."""
    logger.info("%s task worker started, polling for %s tasks...", worker_name, origin)
    while not should_stop:
        try:
            found_task = False
            with Session(engine) as session:
                task = get_pending_task(session, origin=origin)

                if task:
                    found_task = True
                    logger.info(
                        "%s found pending %s task %s of type '%s'",
                        worker_name,
                        origin,
                        task.id,
                        task.task_type,
                    )
                    process_task(session, task)

            if not found_task:
                time.sleep(TASK_POLL_SLEEP_SECONDS)

        except Exception as e:
            logger.error(
                "Error in %s task worker loop: %s",
                worker_name,
                str(e),
                exc_info=True,
            )
            time.sleep(TASK_POLL_SLEEP_SECONDS)

    logger.info("%s task worker stopped", worker_name)


def worker_loop():
    """Run the lesson-page queue and the booklet-page queue in parallel."""
    run_startup_migrations()
    logger.info("Worker started, polling for lesson and booklet tasks...")

    try:
        with Session(engine) as session:
            fail_stale_running_tasks(session)
    except Exception as e:
        logger.error(
            "Failed to reconcile stale running tasks on startup: %s",
            str(e),
            exc_info=True,
        )

    rag_thread = threading.Thread(
        target=rag_embedding_refresh_loop,
        name="rag-embedding-refresh",
        daemon=True,
    )
    task_threads = [
        threading.Thread(
            target=task_worker_loop,
            args=("lesson", TASK_ORIGIN_LESSON),
            name="task-worker-lesson",
            daemon=True,
        ),
        threading.Thread(
            target=task_worker_loop,
            args=("booklet", TASK_ORIGIN_BOOKLET),
            name="task-worker-booklet",
            daemon=True,
        ),
    ]

    rag_thread.start()
    for task_thread in task_threads:
        task_thread.start()

    while not should_stop:
        time.sleep(1)

    logger.info("Worker stopped")
    for task_thread in task_threads:
        task_thread.join(timeout=2)
    rag_thread.join(timeout=2)


def main():
    """Main entry point for running the worker as a standalone process."""
    global should_stop

    def _signal_handler(signum, frame):
        global should_stop
        logger.info("Received shutdown signal, stopping worker...")
        should_stop = True

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    try:
        worker_loop()
    except KeyboardInterrupt:
        logger.info("Worker interrupted by user")
    except Exception as e:
        logger.error(f"Worker crashed: {str(e)}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
