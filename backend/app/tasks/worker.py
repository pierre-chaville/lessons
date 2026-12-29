"""Background worker: polls the task queues and refreshes the RAG embeddings."""

import gc
import logging
import signal
import sys
import threading
import time

from sqlmodel import Session, select

from app.core.database import engine, run_startup_migrations
from app.models import TASK_ORIGIN_BOOKLET, TASK_ORIGIN_LESSON, Task
from app.services.rag_embeddings import rebuild_stale_rag_embeddings
from app.tasks.handlers import process_task, set_lesson_process_status, update_task_status
from app.utils.memory_usage import format_memory_mb, get_rss_memory_mb

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Global flag for graceful shutdown — set to True from outside to stop the loop.
should_stop = False
TASK_POLL_SLEEP_SECONDS = 5
RAG_EMBEDDING_REFRESH_INTERVAL_SECONDS = 15 * 60
RAG_EMBEDDING_REFRESH_SLEEP_SECONDS = 5
RAG_EMBEDDING_REFRESH_STALE_LESSON_LIMIT = 10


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
