"""Change sets: proposals and applications go through the tool layer, which owns every guard (allowlist, sources, hashes, roles)."""
import json
import os
from typing import Any

from moz_planner import config
from moz_planner.agent.session import registry, safe_path
from moz_planner.tools import apply_changes as ac
from moz_planner.tools import compare_runs as cr

from .runs import compare


def list_changes() -> list[dict]:
    rows = []
    if config.CHANGESETS_DIR.exists():
        for p in sorted(config.CHANGESETS_DIR.glob("*.json"), reverse=True):
            rows.append(_brief(json.loads(p.read_text(encoding="utf-8"))))
    return rows


def _brief(cs: dict) -> dict:
    return {"id": cs["id"], "status": cs["status"], "requested_by": cs["requested_by"], "reason": cs["reason"], "input_path": cs["input_path"],
            "n_changes": len(cs.get("diff", [])), "non_yellow": cs.get("non_yellow", 0), "approved_by": cs.get("approved_by"), "output_path": cs.get("output_path")}


def get_change(change_id: str) -> dict | None:
    p = config.changeset_path(change_id)
    return json.loads(p.read_text(encoding="utf-8")) if p is not None and p.exists() else None


def propose(input_path: str, changes: list[dict], reason: str, user: str) -> dict:
    return ac.propose_changes(safe_path(input_path), changes, user, reason)


def apply(change_id: str, user: str, acknowledged_non_yellow: bool = False) -> dict:
    return ac.apply_changes(change_id, user, acknowledged_non_yellow)


def reject(change_id: str, user: str, why: str) -> dict:
    if not config.can(user, "apply_changes"):
        raise ac.Refused(f"{user!r} (role {config.role_of(user)}) may not reject changes")
    cs = get_change(change_id)
    if not cs:
        raise ac.Refused(f"unknown change set {change_id}")
    if cs["status"] != "pending":
        raise ac.Refused(f"change set is {cs['status']}, not pending")
    return ac.reject_changes(change_id, user, why)


def _same_file(a: object, b: object) -> bool:
    return bool(a) and bool(b) and os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))


def _runs_on(input_path: str | None, mode: str) -> list[tuple[str, dict]]:
    """Runs of one plan mode whose input is this file, full runs after preview runs (so the last one is the best choice)."""
    found = [(f"{name}/{mode}", modes[mode]) for name, modes in registry().items() if mode in modes and _same_file(modes[mode].get("input"), input_path)]
    return sorted(found, key=lambda t: t[1]["kind"] == "full")


def result(change_id: str) -> dict | None:
    """The what-if result for one change set: what was changed and assumed, then before vs after for each plan mode that has been run on both
    the original input and the new version. Nothing is calculated here: the comparison is compare_runs, the bottlenecks are the solver's own sheet."""
    cs = get_change(change_id)
    if cs is None:
        return None
    applied = cs["status"] == "applied" and bool(cs.get("output_path"))
    out: dict[str, Any] = {
        "change": {k: cs.get(k) for k in ("id", "status", "requested_by", "approved_by", "reason", "assumptions", "diff", "non_yellow", "input_path", "output_path", "created", "applied")},
        "pairs": [],
        "missing": [],
    }
    out["change"]["assumptions"] = cs.get("assumptions", [])
    if not applied:
        out["state"] = "not_applied"
        return out
    for mode in ("constrained", "unconstrained"):
        before, after = _runs_on(cs["input_path"], mode), _runs_on(cs["output_path"], mode)
        if before and after:
            (b_run, b), (a_run, a) = before[-1], after[-1]
            pair: dict[str, Any] = {"mode": mode, "before_run": b_run, "after_run": a_run, "before_kind": b["kind"], "after_kind": a["kind"],
                                    "compare": compare(b_run, a_run, "before", "after")}
            if a["kind"] == "full" and a.get("path"):
                pair["after_bottlenecks"] = cr.top_bottlenecks(a["path"])
            out["pairs"].append(pair)
        elif before or after:
            out["missing"].append({"mode": mode, "needs": "new version" if before else "original input"})
    out["state"] = "ready" if out["pairs"] else ("no_runs" if not out["missing"] else "one_side")
    return out
