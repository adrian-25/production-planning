"""Inputs, runs, jobs, compare, change sets, approvals and audit. Routers stay thin: the work is in services/ and the tool layer."""
import datetime as dt

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from moz_planner import audit, config
from moz_planner.tools import export_xlsx as ex

from ..core.security import CurrentUser, current_user, require
from ..db import get_db
from ..schemas import ApplyIn, CompareIn, DecideIn, ProposeIn, RejectIn, RunIn, SheetIn
from ..services import approvals, changes, inputs, jobs, runs

router = APIRouter(tags=["planning"])


# ---------- inputs ----------
@router.get("/inputs")
def list_inputs(_: CurrentUser = Depends(current_user)) -> list[dict]:
    return inputs.list_inputs()


@router.get("/inputs/inspect")
def inspect_input(path: str, _: CurrentUser = Depends(current_user)) -> dict:
    return inputs.inspect(path)


@router.get("/inputs/validate")
def validate_input(path: str, _: CurrentUser = Depends(current_user)) -> dict:
    return inputs.validate(path)


@router.post("/inputs")
async def upload_input(file: UploadFile = File(...), user: CurrentUser = Depends(require("upload_input"))) -> dict:
    data = await file.read(inputs.get_settings().max_upload_mb * 1024 * 1024 + 1)
    return await run_in_threadpool(inputs.save_upload, data, file.filename or "", user.username)      # openpyxl is blocking: keep it off the event loop


# ---------- runs ----------
@router.get("/runs")
def list_runs(limit: int = Query(500, ge=1, le=1000), offset: int = Query(0, ge=0), _: CurrentUser = Depends(current_user)) -> list[dict]:
    return runs.list_runs()[offset:offset + limit]


@router.get("/runs/summary")
def run_summary(run: str, _: CurrentUser = Depends(current_user)) -> dict:
    return runs.run_summary(run)


@router.post("/runs/sheet")
def run_sheet(body: SheetIn, _: CurrentUser = Depends(current_user)) -> dict:
    return runs.run_sheet(body.run, body.sheet, body.filters, body.columns, body.limit, body.row_from, body.row_to)


@router.get("/runs/download")
def download_run(run: str, user: CurrentUser = Depends(current_user)) -> FileResponse:
    path = runs.workbook_path(run)
    audit.log("download_output", user.username, run=run)
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------- Excel artifacts made by the assistant ----------
@router.get("/artifacts")
def list_artifacts(_: CurrentUser = Depends(current_user)) -> list[dict]:
    return ex.list_artifacts()


@router.get("/artifacts/download")
def download_artifact(name: str, user: CurrentUser = Depends(current_user)) -> FileResponse:
    try:
        path = ex.artifact_path(name)
    except ex.ExportRefused as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    audit.log("download_artifact", user.username, artifact=name)
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/runs")
def start_run(body: RunIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """An approver's click starts the run (this is the human approval). A planner's request waits for an approver."""
    path = str(inputs.resolve(body.input_path))
    stem = inputs.resolve(body.input_path).stem
    name = body.name or f"{stem}-{body.mode}-{'preview-' if body.preview else ''}{dt.datetime.now().strftime('%m%d-%H%M%S')}"
    params = {"input_path": path, "name": name, "mode": body.mode, "preview": body.preview}
    if user.can("run_solver"):
        job = jobs.enqueue(db, params, requested_by=user.username, approved_by=user.username)
        audit.log("run_requested", user.username, name=name, mode=body.mode, preview=body.preview, approved_by=user.username)
        return {"status": "queued", "job": jobs.as_dict(job)}
    if user.can("propose_changes"):
        req = approvals.request_run(db, user.username, params)
        return {"status": "awaiting_approval", "approval": approvals.as_dict(req)}
    raise HTTPException(status_code=403, detail=f"Your role ({user.role}) may not request a run")


@router.get("/jobs")
def list_jobs(_: CurrentUser = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return jobs.list_jobs(db)


@router.get("/jobs/{job_id}")
def get_job(job_id: str, _: CurrentUser = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    j = jobs.get_job(db, job_id)
    if not j:
        raise HTTPException(status_code=404, detail="unknown job")
    return jobs.as_dict(j)


@router.post("/compare")
def compare(body: CompareIn, _: CurrentUser = Depends(current_user)) -> dict:
    return runs.compare(body.before, body.after, body.label_before, body.label_after)


# ---------- change sets ----------
@router.get("/changes")
def list_changes(limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0), _: CurrentUser = Depends(current_user)) -> list[dict]:
    return changes.list_changes()[offset:offset + limit]


@router.get("/changes/{change_id}")
def get_change(change_id: str, _: CurrentUser = Depends(current_user)) -> dict:
    cs = changes.get_change(change_id)
    if not cs:
        raise HTTPException(status_code=404, detail="unknown change set")
    return cs


@router.get("/changes/{change_id}/result")
def change_result(change_id: str, _: CurrentUser = Depends(current_user)) -> dict:
    res = changes.result(change_id)
    if res is None:
        raise HTTPException(status_code=404, detail="unknown change set")
    return res


@router.post("/changes")
def propose_change(body: ProposeIn, user: CurrentUser = Depends(require("propose_changes"))) -> dict:
    return changes.propose(body.input_path, [c.model_dump() for c in body.changes], body.reason, user.username)


@router.post("/changes/{change_id}/apply")
def apply_change(change_id: str, body: ApplyIn | None = None, user: CurrentUser = Depends(require("apply_changes"))) -> dict:
    return changes.apply(change_id, user.username, bool(body and body.acknowledge_non_yellow))


@router.post("/changes/{change_id}/reject")
def reject_change(change_id: str, body: RejectIn, user: CurrentUser = Depends(require("apply_changes"))) -> dict:
    return changes.reject(change_id, user.username, body.why)


# ---------- approvals ----------
@router.get("/approvals")
def list_approvals(status: str | None = "pending", user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return approvals.list_requests(db, user.username, status or None)


@router.post("/approvals/{request_id}/decide")
def decide_approval(request_id: str, body: DecideIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return approvals.as_dict(approvals.decide(db, request_id, user.username, body.approve, body.reason, body.acknowledge_non_yellow))


# ---------- audit ----------
@router.get("/audit")
def read_audit(last: int = 100, event: str | None = None, _: CurrentUser = Depends(require("read_audit"))) -> list[dict]:
    return audit.read(min(max(last, 1), 1000), event)


@router.get("/audit/verify")
def verify_audit(_: CurrentUser = Depends(require("read_audit"))) -> dict:
    ok, msg = audit.verify()
    return {"ok": ok, "message": msg}


@router.get("/policy")
def policy(_: CurrentUser = Depends(current_user)) -> dict:
    p = config.policy()
    return {"allow_self_approval": config.allow_self_approval(), "approval_timeout_s": p["approval_timeout_s"], "material_banner": config.MATERIAL_BANNER}
