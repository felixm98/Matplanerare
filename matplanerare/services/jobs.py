"""Enkla bakgrundsjobb i en trådpool, med status i databasen.

Räcker för en eller ett par gunicorn-processer: status läses från databasen,
så vilken process som helst kan svara på /api/jobs/<id>. Jobb som avbryts av
en omstart markeras som misslyckade när de är äldre än 15 minuter.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from flask import Flask, current_app

from ..extensions import db
from ..models import GenerationJob, utcnow

log = logging.getLogger(__name__)
_executor: ThreadPoolExecutor | None = None
STALE_AFTER = timedelta(minutes=15)


def _pool(app: Flask) -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=app.config["JOBS_MAX_WORKERS"], thread_name_prefix="job")
    return _executor


def start_job(session_id: str, kind: str, params: dict, work: Callable[[Callable[[str], None]], dict]) -> GenerationJob:
    """work(progress) körs i bakgrunden och ska returnera ett JSON-bart resultat."""
    job = GenerationJob(session_id=session_id, kind=kind, params=params, status="pending", progress="Startar …")
    db.session.add(job)
    db.session.commit()
    app = current_app._get_current_object()  # type: ignore[attr-defined]
    job_id = job.id

    def run() -> None:
        with app.app_context():
            _set(job_id, status="running")

            def progress(msg: str) -> None:
                _set(job_id, progress=msg[:200])

            try:
                result = work(progress)
                _set(job_id, status="done", result=result, progress="Klar")
            except Exception as exc:  # noqa: BLE001 – allt ska bli ett läsbart jobbfel
                from .planner.pipeline import GenerationError

                db.session.rollback()
                if isinstance(exc, GenerationError):
                    message = str(exc)
                else:
                    log.exception("Jobb %s misslyckades", job_id)
                    message = "Något gick fel när listan skulle skapas. Försök igen."
                _set(job_id, status="error", error=message, progress=None)
            finally:
                db.session.remove()

    if app.config.get("JOBS_RUN_SYNC"):
        run()
    else:
        _pool(app).submit(run)
    return job


def _set(job_id: str, **fields) -> None:
    # Egen transaktion så att framsteg syns direkt för pollande klienter
    db.session.execute(db.update(GenerationJob).where(GenerationJob.id == job_id).values(updated_at=utcnow(), **fields))
    db.session.commit()


def get_job(job_id: str, session_id: str) -> GenerationJob | None:
    job = db.session.execute(db.select(GenerationJob).filter_by(id=job_id, session_id=session_id)).scalar_one_or_none()
    if job and job.status in {"pending", "running"} and job.updated_at and utcnow() - job.updated_at > STALE_AFTER:
        job.status, job.error = "error", "Jobbet avbröts (servern startades om). Försök igen."
        db.session.commit()
    return job
