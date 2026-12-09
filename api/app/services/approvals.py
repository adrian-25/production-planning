"""Approval requests: one person asks, a DIFFERENT person with the approver role decides (unless policy allows self-approval)."""
import datetime as dt
import json
import time

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from moz_planner import audit, config
from moz_planner.agent.session import Session as AgentSession

from ..models import ApprovalRequest
from . import jobs

KIND_PERMISSION = {"apply_changes": "apply_changes", "run_solver": "run_solver"}


class ApprovalError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


def describe(kind: str, args: dict) -> str:
    return AgentSession(user="", current_input="").describe(kind, args)


def create_request(db: Session, kind: str, args: dict, description: str, source: str, requested_by: str) -> ApprovalRequest:
    if kind not in KIND_PERMISSION:
        raise ApprovalError(f"unknown approval kind {kind!r}")
    req = ApprovalRequest(kind=kind, args=args, description=description, source=source, requested_by=requested_by)
    db.add(req)
    db.commit()
    audit.log("approval_requested", requested_by, request=req.id, kind=kind, source=source, args=args)
    return req


def request_run(db: Session, requested_by: str, params: dict) -> ApprovalRequest:
    clean = jobs.check_params(db, params)
    return create_request(db, "run_solver", clean, describe("run_solver", {"input_path": clean["input_path"], "name": clean["name"],
                                                                         "mode": clean["mode"], "preview": clean["preview"]}), "ui", requested_by)


def non_yellow_count(r: ApprovalRequest) -> int:
    """How many cells of the change set behind this request are outside the planner's yellow cells (0 for anything else)."""
    if r.kind != "apply_changes":
        return 0
    p = config.changeset_path((r.args or {}).get("change_set_id"))
    if p is None or not p.exists():
        return 0
    return int(json.loads(p.read_text(encoding="utf-8")).get("non_yellow", 0))


def as_dict(r: ApprovalRequest) -> dict:
    return {"id": r.id, "kind": r.kind, "args": r.args, "description": r.description, "source": r.source, "requested_by": r.requested_by,
            "needs_ack": non_yellow_count(r) > 0,
            "status": r.status, "decided_by": r.decided_by, "reason": r.reason, "created": r.created.isoformat(),
            "decided": r.decided.isoformat() if r.decided else None}


def list_requests(db: Session, username: str, status: str | None = "pending") -> list[dict]:
    """Approvers see everything waiting for them; everyone else sees only their own requests."""
    q = select(ApprovalRequest).order_by(ApprovalRequest.created.desc()).limit(100)
    if status:
        q = q.where(ApprovalRequest.status == status)
    rows = db.execute(q).scalars().all()
    sees_all = config.can(username, "apply_changes") or config.can(username, "run_solver")
    return [as_dict(r) for r in rows if sees_all or r.requested_by == username]


def _rows(result: object) -> int:
    """Rows changed by an UPDATE (0 when another request got there first)."""
    return int(getattr(result, "rowcount", 0))


def decide(db: Session, request_id: str, decider: str, approve: bool, reason: str | None = None, acknowledge_non_yellow: bool = False) -> ApprovalRequest:
    req = db.get(ApprovalRequest, request_id)
    if not req:
        raise ApprovalError("unknown approval request", 404)
    if req.status != "pending":
        raise ApprovalError(f"request is already {req.status}", 409)
    if not config.can(decider, KIND_PERMISSION[req.kind]):
        audit.log("refuse", decider, tool="approve", request=request_id, why="role")
        raise ApprovalError(f"{decider!r} (role {config.role_of(decider)}) may not approve this", 403)
    if approve and req.requested_by.strip().lower() == decider.strip().lower() and not config.allow_self_approval():
        audit.log("refuse", decider, tool="approve", request=request_id, why="self-approval")
        raise ApprovalError("you cannot approve your own request; another approver must decide", 403)
    if approve and non_yellow_count(req) and not acknowledge_non_yellow:
        raise ApprovalError(f"{non_yellow_count(req)} cell(s) are outside the planner's yellow cells. Tick the acknowledgement to approve.", 400)
    new_status = "approved" if approve else "declined"
    # Claim the request atomically: only one decision (or the timeout) can move it out of "pending", so two approvers, a double click, or an
    # approval racing the expiry cannot overwrite each other.
    claimed = _rows(db.execute(update(ApprovalRequest).where(ApprovalRequest.id == request_id, ApprovalRequest.status == "pending")
                         .values(status=new_status, decided_by=decider, reason=reason, decided=_now())))
    db.commit()
    if claimed != 1:
        db.refresh(req)
        raise ApprovalError(f"request is already {req.status}", 409)
    if approve and req.source == "ui" and req.kind == "run_solver":
        try:
            jobs.enqueue(db, req.args, requested_by=req.requested_by, approved_by=decider)
        except jobs.JobRefused as e:
            db.execute(update(ApprovalRequest).where(ApprovalRequest.id == request_id).values(status="pending", decided_by=None, reason=None, decided=None))
            db.commit()
            raise ApprovalError(str(e), 409) from e
    db.refresh(req)
    audit.log("approval_decision", decider, request=request_id, kind=req.kind, decision=req.status, requested_by=req.requested_by, source=req.source,
              non_yellow_acknowledged=bool(approve and acknowledge_non_yellow and non_yellow_count(req)))
    return req


def wait_for_decision(factory: sessionmaker, request_id: str, timeout_s: float, poll_s: float = 1.0) -> tuple[bool, str, str]:
    """Blocking (run it in a thread): returns (approved, approver, reason). Expires the request when nobody answers."""
    deadline = time.monotonic() + timeout_s
    while True:
        with factory() as db:
            req = db.get(ApprovalRequest, request_id)
            if req.status == "approved":
                return True, req.decided_by or "", ""
            if req.status == "declined":
                return False, req.decided_by or "", req.reason or ""
            if time.monotonic() >= deadline:
                expired = _rows(db.execute(update(ApprovalRequest).where(ApprovalRequest.id == request_id, ApprovalRequest.status == "pending")
                                     .values(status="expired", decided=_now())))
                db.commit()
                if expired != 1:
                    continue                                   # someone decided at the last moment: read their decision on the next pass
                audit.log("approval_expired", req.requested_by, request=request_id, kind=req.kind)
                return False, "", "No approver answered in time. Ask the person to try again when an approver is available."
        time.sleep(poll_s)
