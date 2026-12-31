"""Background worker: polls the task queues and refreshes the RAG embeddings."""

import gc
import logging
import os
import signal
import socket
import sys
import threading
import time
from datetime import timedelta
from uuid import uuid4

from sqlmodel import Session, select

from app import crud
from app.core.database import check_schema_version, engine
from app.models import TASK_ORIGIN_BOOKLET, TASK_ORIGIN_LESSON, Task
from app.services.rag_embeddings import rebuild_stale_rag_embeddings
from app.tasks.handlers import process_task, set_lesson_process_status, update_task_status
from app.utils.dates import utc_now
from app.utils.memory_usage import format_memory_mb, get_rss_memory_mb

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Global flag for graceful shutdown — set to True from outside to stop the loop.
should_stop = False
# Identifies this process in the tasks that it runs.
WORKER_ID = f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:8]}"
HEARTBEAT_INTERVAL_SECONDS = 15
# Without a heartbeat for this long, the worker of a task is considered dead.
ABANDONED_TASK_SECONDS = 120
# Time left to the current tasks at shutdown. Keep it below the shutdown delay of Render (30 seconds by default).
SHUTDOWN_GRACE_SECONDS = float(os.getenv("WORKER_SHUTDOWN_GRACE_SECONDS") or 20)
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


def fail_abandoned_tasks(session: Session) -> None:
    """Fail the running tasks whose worker crashed. Not queued again: the task may be the cause of the crash."""
    silent_since = utc_now() - timedelta(seconds=ABANDONED_TASK_SECONDS)
    for task in crud.get_abandoned_tasks(session, silent_since):
        logger.warning("Task %s has no active worker; marking it as failed", task.id)
        update_task_status(
            session,
            task,
            "failed",
            error="The worker stopped unexpectedly during this task (e.g. crash or lack of memory). Launch it again.",
        )
        lesson_id = (task.parameters or {}).get("lesson_id")
        if lesson_id:
            set_lesson_process_status(session, lesson_id, None)


def heartbeat_loop() -> None:
    """Confirm the tasks of this worker, and fail those of crashed workers.

    Continues during shutdown, while the current tasks finish.
    """
    while True:
        try:
            with Session(engine) as session:
                # First our own tasks: after a database outage they would look abandoned.
                crud.record_heartbeat(session, WORKER_ID)
                fail_abandoned_tasks(session)
        except Exception as e:
            logger.error("Error in heartbeat loop: %s", str(e), exc_info=True)
        time.sleep(HEARTBEAT_INTERVAL_SECONDS)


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
                found_task = task is not None

                # Another worker may take the task first: two of them run during a deploy.
                if task and crud.claim_task(session, task, WORKER_ID):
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


def worker_loop() -> bool:
    """Run the lesson-page queue and the booklet-page queue in parallel, until the shutdown.

    Return False if tasks were interrupted: the process must then exit at once.
    """
    check_schema_version()
    logger.info("Worker %s started, polling for lesson and booklet tasks...", WORKER_ID)

    heartbeat_thread = threading.Thread(target=heartbeat_loop, name="task-heartbeat", daemon=True)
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

    heartbeat_thread.start()
    rag_thread.start()
    for task_thread in task_threads:
        task_thread.start()

    while not should_stop:
        time.sleep(1)

    logger.info("Waiting up to %s seconds for the current tasks to finish...", SHUTDOWN_GRACE_SECONDS)
    deadline = time.monotonic() + SHUTDOWN_GRACE_SECONDS
    for task_thread in task_threads:
        task_thread.join(timeout=max(0, deadline - time.monotonic()))
    finished = not any(task_thread.is_alive() for task_thread in task_threads)
    if not finished:
        with Session(engine) as session:
            for task in crud.requeue_running_tasks(session, WORKER_ID):
                logger.warning("Task %s was not finished before the shutdown; back in the queue", task.id)
    logger.info("Worker stopped")
    return finished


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
        finished = worker_loop()
    except Exception as e:
        logger.error(f"Worker crashed: {str(e)}", exc_info=True)
        sys.exit(1)

    if not finished:
        # The threads of the interrupted tasks still run: a normal exit could let them
        # write their results although the tasks are back in the queue.
        logging.shutdown()
        sys.stdout.flush()
        os._exit(0)


if __name__ == "__main__":
    main()
