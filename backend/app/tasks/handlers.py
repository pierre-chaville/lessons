"""Processing of one task: dispatch by type, and update of the task and lesson statuses."""

import gc
import logging
from datetime import datetime

from sqlmodel import Session

from app.models import Task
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
from app.services.glossary.completion import GLOSSARY_TASK_TYPE, complete_glossary_entries
from app.services.lesson_ideas import IDEAS_TASK_TYPE, extract_lesson_ideas
from app.services.shared.llm_utils import get_token_usage_tracker, reset_token_usage_tracker
from app.services.synthesis.planning import SYNTHESIS_TASK_TYPES, WRITE_TASK_TYPE, run_synthesis_task
from app.services.synthesis.writing import run_writing_task
from app.tasks.costs import build_llm_result
from app.utils.memory_usage import format_memory_mb, get_rss_memory_mb

logger = logging.getLogger(__name__)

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


def set_lesson_process_status(session: Session, lesson_id: int, status: str | None):
    """Set the process_status on a lesson."""
    lesson = session.get(Lesson, lesson_id)
    if lesson:
        lesson.process_status = status
        session.add(lesson)
        session.commit()
        session.refresh(lesson)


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
            result=build_llm_result(session, {"mode": "multimodal"}, get_token_usage_tracker()),
        )
        return
    update_task_status(
        session,
        task,
        "completed",
        result=build_llm_result(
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
                result=build_llm_result(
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
                result=build_llm_result(session, {}, get_token_usage_tracker()),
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
                result=build_llm_result(session, {}, get_token_usage_tracker()),
            )
            return

        update_task_status(
            session,
            task,
            "completed",
            result=build_llm_result(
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
                result=build_llm_result(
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
                result=build_llm_result(session, {}, get_token_usage_tracker()),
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
                result=build_llm_result(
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
                result=build_llm_result(session, {}, get_token_usage_tracker()),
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
                result=build_llm_result(session, {"lesson_id": lesson_id}, get_token_usage_tracker()),
            )
            return

        if success:
            update_task_status(
                session,
                task,
                "completed",
                result=build_llm_result(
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
                result=build_llm_result(session, {}, get_token_usage_tracker()),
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
                result=build_llm_result(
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
                result=build_llm_result(session, {}, get_token_usage_tracker()),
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
        result=build_llm_result(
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
        result=build_llm_result(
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
        result=build_llm_result(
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
            extra_kwargs["result"] = build_llm_result(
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
