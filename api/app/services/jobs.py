"""Solver jobs. The API only queues; the worker (or the inline dev worker) runs them one at a time."""
import datetime as dt
import inspect
from collections.abc import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from moz_planner import config
from moz_planner.agent.session import registry
from moz_planner.tools import run_solver as rs

from ..core.scrub import scrub
from ..models import Job

NAME_RE = config.RUN_NAME


class JobRefused(Exception):
    pass


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


def check_params(db: Session, params: dict) -> dict:
    name, mode = params.get("name", ""), params.get("mode", "both")
    if not NAME_RE.fullmatch(name):
        raise JobRefused("run name must start with a letter or digit and may only contain letters, digits, _ . - (max 80)")
    if mode not in ("both", "constrained", "unconstrained"):
        raise JobRefused("mode must be both, constrained or unconstrained")
    # Windows folders are case-insensitive, so "Dec26" and "dec26" are the same run folder.
    taken = {n.replace("[preview]", "").lower() for n in registry()}
    if config.OUTPUTS_DIR.exists():
        taken |= {d.name.lower() for d in config.OUTPUTS_DIR.iterdir()}
    active = {str(j.params["name"]).lower() for j in db.execute(select(Job).where(Job.status.in_(("queued", "running")))).scalars()}
    if name.lower() in taken or name.lower() in active:
        raise JobRefused(f"a run called {name!r} already exists; pick another name")
    return {"input_path": params["input_path"], "name": name, "mode": mode, "preview": bool(params.get("preview", False))}


def enqueue(db: Session, params: dict, requested_by: str, approved_by: str) -> Job:
    clean = check_params(db, params)
    job = Job(params=clean, requested_by=requested_by, approved_by=approved_by)
    db.add(job)
    db.commit()
    return job


def claim_next(db: Session) -> Job | None:
    """Atomically take the oldest queued job (safe with more than one worker)."""
    for job in db.execute(select(Job).where(Job.status == "queued").order_by(Job.created).limit(5)).scalars():
        res = db.execute(update(Job).where(Job.id == job.id, Job.status == "queued").values(status="running", started=_now()))
        db.commit()
        if getattr(res, "rowcount", 0) == 1:
            db.refresh(job)
            return job
    return None


def execute(db: Session, job: Job, runner: Callable = rs.run_solver) -> Job:
    p = job.params

    def on_progress(stage: str) -> None:
        job.progress = stage[:200]
        db.commit()

    try:
        extra = {"on_progress": on_progress} if "on_progress" in inspect.signature(runner).parameters else {}
        manifest = runner(p["input_path"], p["mode"], p["name"], job.approved_by, preview=p["preview"], **extra)
        job.result = {"name": p["name"], "kind": manifest.get("kind"), "seconds": manifest.get("seconds"), "mode": manifest.get("mode")}
        job.status = "done"
    except Exception as e:                                   # noqa: BLE001 - surfaced to the user, never swallowed
        job.status, job.error = "failed", scrub(f"{type(e).__name__}: {e}", 2000)
    job.finished = _now()
    job.progress = None
    db.commit()
    return job


def run_next(db: Session, runner: Callable = rs.run_solver) -> Job | None:
    job = claim_next(db)
    return execute(db, job, runner) if job else None


def recover_stuck(db: Session) -> int:
    """A job still 'running' when the worker starts belongs to a worker that died: mark it failed (never silently re-run)."""
    n = 0
    for job in db.execute(select(Job).where(Job.status == "running")).scalars():
        job.status, job.error, job.finished = "failed", "worker stopped while this job was running", _now()
        n += 1
    db.commit()
    return n


def as_dict(j: Job) -> dict:
    return {"id": j.id, "status": j.status, "params": j.params, "requested_by": j.requested_by, "approved_by": j.approved_by,
            "created": j.created.isoformat(), "started": j.started.isoformat() if j.started else None,
            "finished": j.finished.isoformat() if j.finished else None, "result": j.result, "error": j.error, "progress": j.progress}


def list_jobs(db: Session, limit: int = 50) -> list[dict]:
    return [as_dict(j) for j in db.execute(select(Job).order_by(Job.created.desc()).limit(limit)).scalars()]


def get_job(db: Session, job_id: str) -> Job | None:
    return db.get(Job, job_id)

