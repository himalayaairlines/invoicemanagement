"""Celery app and the job runner.

Every background job is a job_runs row created in the same transaction as the change that
needs it. The Celery message only carries the row id, so a lost message or a crashed
worker leaves a visible QUEUED/FAILED row that can be retried from Administration.
Handlers are idempotent, so retries and duplicate deliveries are harmless.
"""
import logging
import traceback
import uuid
from collections.abc import Callable

from celery import Celery
from celery.signals import setup_logging, worker_process_init
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import session_scope
from .logging_setup import configure_logging, init_sentry
from .models import JobRun

log = logging.getLogger("afin.jobs")
settings = get_settings()

celery_app = Celery("afin", broker=settings.redis_url)
celery_app.conf.update(
    task_always_eager=settings.celery_always_eager,
    task_eager_propagates=False,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=300,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 900},
    task_ignore_result=True,
    beat_schedule={"requeue-stuck-jobs": {"task": "afin.requeue_stuck", "schedule": 300.0}},
)

MAX_ATTEMPTS = 4

# No background jobs are registered at present. Jobs left from removed features finish as succeeded.
HANDLERS: dict[str, Callable[[Session, dict], None]] = {}


@setup_logging.connect
def _setup_logging(**_):
    """Same JSON log format as the API (stops Celery installing its own handlers)."""
    configure_logging(settings.log_level)


@worker_process_init.connect
def _setup_process(**_):
    init_sentry(settings.sentry_dsn, settings.app_env)


def enqueue(db: Session, task_name: str, **args: str) -> JobRun:
    """Add the job row to the caller's transaction. Call dispatch() after commit."""
    assert task_name in HANDLERS
    job = JobRun(task_name=task_name, args=args)
    db.add(job)
    db.flush()
    return job


def dispatch(job_id: uuid.UUID) -> None:
    try:
        run_job.delay(str(job_id))
    except Exception:  # broker down: the QUEUED row remains and the sweeper will pick it up
        log.exception("job dispatch failed", extra={"job_id": str(job_id)})


def execute_job(job_id: uuid.UUID) -> bool:
    """Run one job. Returns True on success."""
    with session_scope() as db:
        job = db.execute(select(JobRun).where(JobRun.id == job_id).with_for_update(skip_locked=True)).scalar_one_or_none()
        if job is None or job.status == "SUCCEEDED":
            return True
        job.status, job.attempts = "RUNNING", job.attempts + 1
        name, args = job.task_name, dict(job.args)
    try:
        with session_scope() as db:
            handler = HANDLERS.get(name)
            if handler is not None:
                handler(db, args)
            db.get(JobRun, job_id).status = "SUCCEEDED"
        log.info("job succeeded", extra={"job_id": str(job_id), "task": name})
        return True
    except Exception as exc:
        log.exception("job failed", extra={"job_id": str(job_id), "task": name})
        with session_scope() as db:
            job = db.get(JobRun, job_id)
            job.status = "FAILED"
            job.last_error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-3000:]}"
        return False


@celery_app.task(name="afin.run_job", bind=True, max_retries=MAX_ATTEMPTS - 1)
def run_job(self, job_id: str) -> None:
    ok = execute_job(uuid.UUID(job_id))
    if not ok and not self.request.is_eager and self.request.retries < self.max_retries:
        raise self.retry(countdown=30 * 2 ** self.request.retries)


@celery_app.task(name="afin.requeue_stuck")
def requeue_stuck() -> int:
    """Re-dispatch jobs left QUEUED or RUNNING for over 10 minutes (lost message, killed worker)."""
    from datetime import datetime, timedelta, timezone
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)
    with session_scope() as db:
        ids = list(db.execute(select(JobRun.id).where(
            JobRun.status.in_(("QUEUED", "RUNNING")), JobRun.updated_at < cutoff,
            JobRun.attempts < MAX_ATTEMPTS)).scalars())
    for job_id in ids:
        dispatch(job_id)
    return len(ids)
