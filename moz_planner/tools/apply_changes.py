"""propose_changes / apply_changes: the ONLY way an input workbook changes.

Flow (human in the loop):
  1. propose_changes(input, changes, requested_by, reason)  -> change set saved as 'pending', diff returned. Nothing is written.
  2. A person with the approver role looks at the diff.
  3. apply_changes(change_set_id, approved_by)              -> writes a NEW versioned copy of the input. The original is never touched.
Every step is appended to the audit log. Refusals are logged too.

A change: {sheet, key: {col: value}, column, old, new, reason, source}
  - (sheet, column) must be on the allowlist (config/editable_cells.json). Anything else is refused.
  - `old` must equal the current cell value (stale or wrong diffs are refused).
  - `source` must be user_stated / psi / planner_decision. A value the model made up is refused.
  - numeric columns accept numbers only; blank -> number is allowed only with source user_stated/psi (nothing is invented).
Every applied change set also adds a Run_Control row WHATIF_<id> with Confirmed = N.
"""
import datetime
import json
import pathlib
import re
import uuid

from .. import audit, config, xl
from .validate_input import validate_input


class Refused(Exception):
    pass


# The planner's own cells carry this fill in the monthly input workbook ("Yellow cells are planner-editable", Read_Me).
YELLOW_FILLS = {"FFFFF2CC", "FFFFFF00", "FFFFFFCC", "FFFFFF99", "FFFFE699", "FFFFEB9C"}


def _is_yellow(cell) -> bool:
    f = cell.fill
    if f is None or f.fill_type != "solid":
        return False
    sc = f.start_color
    return sc is not None and sc.type == "rgb" and str(sc.rgb).upper() in YELLOW_FILLS


def _marks_yellow(wbf) -> bool:
    """Does this workbook mark any planner cells yellow at all? (A reconstructed or synthetic input may not.) Cached on the workbook object."""
    cached = getattr(wbf, "_moz_marks_yellow", None)
    if cached is None:
        cached = any(_is_yellow(c) for ws in wbf.worksheets if ws.title in config.INPUT_SHEETS for row in ws.iter_rows(min_row=4) for c in row if c.value is not None)
        wbf._moz_marks_yellow = cached
    return cached


def _find_row(ws, hm, key: dict, header_row=3):
    hits = []
    for r in range(header_row + 1, ws.max_row + 1):
        if ws.cell(r, 1).value is None:
            continue
        ok = True
        for k, v in key.items():
            if k not in hm:
                raise Refused(f"key column {k!r} not in sheet {ws.title}")
            cell = ws.cell(r, hm[k]).value
            if str(cell).strip().upper() != str(v).strip().upper():
                ok = False
                break
        if ok:
            hits.append(r)
    return hits


def _check_change(wbv, wbf, ch: dict) -> dict:
    """Validate one change against allowlist + current workbook. Returns the diff row. Raises Refused."""
    need = ("sheet", "key", "column", "old", "new", "reason", "source")
    miss = [k for k in need if k not in ch]
    if miss:
        raise Refused(f"change is missing {miss}")
    if not str(ch["reason"]).strip():
        raise Refused("a reason is required")
    cfg = config.load_editable()
    if ch["source"] in cfg["refused_sources"] or ch["source"] not in cfg["allowed_sources"]:
        raise Refused(f"source {ch['source']!r} is not accepted: a value must come from the user, the PSI or a planner decision, never from the assistant's own estimate")
    sheet, col = ch["sheet"], ch["column"]
    rule = config.editable_rule(sheet, col)
    if rule is None:
        raise Refused(f"{sheet}.{col} is not an editable input (allowlist: config/editable_cells.json). Outputs and PSI-derived data cannot be changed here")
    if sheet not in wbv.sheetnames:
        raise Refused(f"sheet {sheet} not found")
    ws, wsf = wbv[sheet], wbf[sheet]
    hm = xl.header_map(ws)
    if col not in hm:
        raise Refused(f"column {col!r} does not exist in {sheet} (adding columns is not supported; ask the planner to add it)")
    if set(ch["key"]) != set(rule["key"]):
        raise Refused(f"{sheet} rows are identified by {rule['key']}, got {sorted(ch['key'])}")
    if "key_values" in rule and str(ch["key"].get("Parameter")) not in rule["key_values"]:
        raise Refused(f"only these {sheet} rows are editable: {rule['key_values']}")
    rows = _find_row(ws, hm, ch["key"])
    if len(rows) == 0:
        raise Refused(f"no row in {sheet} for key {ch['key']} (adding rows is not supported: nothing is invented)")
    if len(rows) > 1:
        raise Refused(f"key {ch['key']} matches {len(rows)} rows in {sheet}; refusing to guess which one")
    r = rows[0]
    cur = ws.cell(r, hm[col]).value
    curf = wsf.cell(r, hm[col]).value
    if isinstance(curf, str) and curf.startswith("="):
        raise Refused(f"{sheet}!{wsf.cell(r, hm[col]).coordinate} holds a formula; it would lose its cached value. Replace the formula with a value in Excel first")
    old_ok = (cur == ch["old"]) or (xl.is_num(cur) and xl.is_num(ch["old"]) and abs(cur - ch["old"]) < 1e-9) or (cur in (None, "") and ch["old"] in (None, ""))
    if not old_ok:
        raise Refused(f"{sheet}!{ws.cell(r, hm[col]).coordinate} currently holds {cur!r}, not {ch['old']!r}")
    new = ch["new"]
    if isinstance(new, dict):                       # deterministic arithmetic done here, never by the model: {"scale": 1.2} or {"add": 500}
        if set(new) not in ({"scale"}, {"add"}) or not xl.is_num(next(iter(new.values()))):
            raise Refused(f"new must be a value, {{'scale': number}} or {{'add': number}}, got {new!r}")
        if not xl.is_num(cur):
            raise Refused(f"cannot {next(iter(new))} a blank or non-numeric cell ({cur!r}); give an explicit value")
        new = round(cur * new["scale"], 3) if "scale" in new else round(cur + new["add"], 3)
    if rule.get("numeric") and not (xl.is_num(new) or new is None):
        raise Refused(f"{sheet}.{col} takes numbers only, got {new!r}")
    if rule.get("numeric") and xl.is_num(new) and new < 0:
        raise Refused(f"{sheet}.{col} cannot be negative")
    if "allowed_values" in rule and str(new).strip().upper() not in rule["allowed_values"]:
        raise Refused(f"{sheet}.{col} accepts {rule['allowed_values']}, got {new!r}")
    if sheet == "Plan_Policy" and re.match(r"^Cover_Band_\d+_Days$", str(ch["key"]["Parameter"])):
        ss = next((ws.cell(rr, 2).value for rr in range(4, ws.max_row + 1) if ws.cell(rr, 1).value == "Safety_Stock_Days"), None)
        if new not in (None, "") and (not xl.is_num(new) or new <= 0 or (xl.is_num(ss) and new >= ss)):
            raise Refused(f"a cover band must be > 0 and < Safety_Stock_Days ({ss})")
    yellow = _is_yellow(wsf.cell(r, hm[col])) if _marks_yellow(wbf) else None          # None: this workbook has no yellow marking, so it cannot be checked
    return {"sheet": sheet, "cell": ws.cell(r, hm[col]).coordinate, "row": r, "key": ch["key"], "column": col,
            "old": cur, "new": new, "reason": ch["reason"], "source": ch["source"], "what_if": rule.get("what_if"), "yellow": yellow}


def _formula_guard(path):
    """Saving with openpyxl drops cached formula values and the solver reads cached values. Refuse unless the only formulas sit in
    stray columns after the last horizon month of Demand_Forecast (ignored by the solver)."""
    wbf = xl.load(path, False)
    _, stray = xl.horizon(xl.load(path, True)["Demand_Forecast"])
    stray_cols = {c for c, _ in stray}
    bad = []
    for ws in wbf.worksheets:
        if ws.title not in config.INPUT_SHEETS:
            continue
        for row in ws.iter_rows(min_row=4):
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("=") and not (ws.title == "Demand_Forecast" and c.column in stray_cols):
                    bad.append(f"{ws.title}!{c.coordinate}")
    if bad:
        raise Refused(f"{len(bad)} formula cell(s) in solver-read columns (e.g. {bad[:3]}): a script save would drop their values. Convert them to values in Excel first")


def propose_changes(input_path, changes: list[dict], requested_by: str, reason: str, assumptions: list[str] | None = None) -> dict:
    """assumptions: what the requester takes the change to mean, in plain words; stored with the change set, shown to the approver and copied to Run_Control."""
    if not config.can(requested_by, "propose_changes"):
        audit.log("refuse", requested_by, tool="propose_changes", why="role", input=str(input_path))
        raise Refused(f"{requested_by!r} (role {config.role_of(requested_by)}) may not propose changes")
    wbv, wbf = xl.load(input_path, True), xl.load(input_path, False)
    if any(sh not in wbv.sheetnames for sh in config.INPUT_SHEETS):
        audit.log("refuse", requested_by, tool="propose_changes", why="not an input workbook", input=str(input_path))
        raise Refused("this is not an input workbook (it lacks input sheets; solver outputs cannot be edited, only the input and a re-run)")
    _formula_guard(input_path)
    diff, errors = [], []
    for i, ch in enumerate(changes):
        try:
            diff.append(_check_change(wbv, wbf, ch))
        except Refused as e:
            errors.append({"change_no": i + 1, "refused": str(e), "change": ch})
    cid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    cs = {"id": cid, "status": "pending" if not errors else "rejected", "requested_by": requested_by, "reason": reason,
          "input_path": str(input_path), "input_sha256": config.sha256_file(input_path),
          "assumptions": [str(a).strip() for a in (assumptions or []) if str(a).strip()],
          "created": datetime.datetime.now().isoformat(timespec="seconds"), "diff": diff, "errors": errors,
          "non_yellow": sum(1 for d in diff if d.get("yellow") is False)}
    if errors:
        audit.log("refuse", requested_by, tool="propose_changes", change_set=cid, errors=[e["refused"] for e in errors], input=str(input_path))
        return cs                                  # nothing saved as applicable; the caller shows the reasons
    config.CHANGESETS_DIR.mkdir(parents=True, exist_ok=True)
    (config.CHANGESETS_DIR / f"{cid}.json").write_text(json.dumps(cs, indent=2, default=str), encoding="utf-8")
    audit.log("propose", requested_by, change_set=cid, input=str(input_path), input_sha256=cs["input_sha256"], n_changes=len(diff), reason=reason, assumptions=cs["assumptions"], non_yellow=cs["non_yellow"])
    return cs


def _next_version_path(input_path) -> pathlib.Path:
    config.INPUTS_DIR.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"_v\d+$", "", pathlib.Path(input_path).stem)
    n = 1
    while (config.INPUTS_DIR / f"{stem}_v{n}.xlsx").exists():
        n += 1
    return config.INPUTS_DIR / f"{stem}_v{n}.xlsx"


def apply_changes(change_set_id: str, approved_by: str, acknowledged_non_yellow: bool = False) -> dict:
    """acknowledged_non_yellow: the approver has seen that some cells are outside the planner's yellow cells and accepts that."""
    p = config.changeset_path(change_set_id)
    if p is None or not p.exists():
        raise Refused("unknown change set")
    cs = json.loads(p.read_text(encoding="utf-8"))
    if cs.get("non_yellow", 0) and not acknowledged_non_yellow:
        audit.log("refuse", approved_by, tool="apply_changes", change_set=change_set_id, why="non-yellow cells not acknowledged")
        raise Refused(f"{cs['non_yellow']} cell(s) in this change set are outside the planner's yellow cells. The approver must tick the acknowledgement before it can be applied")
    if not config.can(approved_by, "apply_changes"):
        audit.log("refuse", approved_by, tool="apply_changes", change_set=change_set_id, why="role")
        raise Refused(f"{approved_by!r} (role {config.role_of(approved_by)}) may not approve changes")
    if cs["status"] != "pending":
        raise Refused(f"change set is {cs['status']}, not pending")
    if cs["requested_by"].strip().lower() == str(approved_by).strip().lower() and not config.allow_self_approval():
        audit.log("refuse", approved_by, tool="apply_changes", change_set=change_set_id, why="self-approval")
        raise Refused("a change set cannot be approved by the person who requested it; another approver must apply it")
    src = cs["input_path"]
    if config.sha256_file(src) != cs["input_sha256"]:
        audit.log("refuse", approved_by, tool="apply_changes", change_set=change_set_id, why="input changed since proposal")
        raise Refused("the input file changed since the proposal: propose again")
    before = validate_input(src)
    wbf = xl.load_fresh(src, data_only=False)
    wbv = xl.load(src, True)
    wbc = xl.load(src, False)
    # re-verify every change against the file (defence in depth), then write
    for d in cs["diff"]:
        ch = {"sheet": d["sheet"], "key": d["key"], "column": d["column"], "old": d["old"], "new": d["new"], "reason": d["reason"], "source": d["source"]}
        _check_change(wbv, wbc, ch)
        wbf[d["sheet"]][d["cell"]].value = d["new"]
    # Run_Control: every applied what-if is an unconfirmed assumption
    rc = wbf["Run_Control"]
    r = rc.max_row + 1
    summ = "; ".join(f"{d['sheet']}.{d['column']} {d['key']}: {d['old']!r} -> {d['new']!r}" for d in cs["diff"])
    rc.cell(r, 1, f"WHATIF_{change_set_id}"); rc.cell(r, 2, f"{len(cs['diff'])} change(s)"); rc.cell(r, 3, "text"); rc.cell(r, 4, "N")
    assum = (" Assumptions: " + " | ".join(cs.get("assumptions", [])) + ".") if cs.get("assumptions") else ""
    rc.cell(r, 5, f"Requested by {cs['requested_by']}, approved by {approved_by}. Reason: {cs['reason']}.{assum} {summ}"[:1500])
    out = _next_version_path(src)
    wbf.save(out)
    after = validate_input(out)
    new_err = [f for f in after["findings"] if f["severity"] == "ERROR" and f["id"] not in {x["id"] for x in before["findings"] if x["severity"] == "ERROR"}]
    if new_err:
        out.unlink()
        audit.log("refuse", approved_by, tool="apply_changes", change_set=change_set_id, why="validation errors introduced", errors=[e["message"] for e in new_err])
        raise Refused("the changed workbook would fail validation: " + "; ".join(e["message"] for e in new_err))
    cs.update(status="applied", approved_by=approved_by, applied=datetime.datetime.now().isoformat(timespec="seconds"),
              output_path=str(out), output_sha256=config.sha256_file(out))
    p.write_text(json.dumps(cs, indent=2, default=str), encoding="utf-8")
    audit.log("apply", approved_by, change_set=change_set_id, requested_by=cs["requested_by"], input=src, input_sha256=cs["input_sha256"],
              output=str(out), output_sha256=cs["output_sha256"], non_yellow_acknowledged=cs.get("non_yellow", 0) if acknowledged_non_yellow else 0,
              changes=[{"sheet": d["sheet"], "cell": d["cell"], "column": d["column"], "key": d["key"], "old": d["old"], "new": d["new"], "reason": d["reason"], "yellow": d.get("yellow")} for d in cs["diff"]])
    return cs


def reject_changes(change_set_id: str, rejected_by: str, why: str) -> dict:
    p = config.changeset_path(change_set_id)
    if p is None or not p.exists():
        raise Refused("unknown change set")
    cs = json.loads(p.read_text(encoding="utf-8"))
    cs.update(status="rejected_by_human", rejected_by=rejected_by, rejected_reason=why)
    p.write_text(json.dumps(cs, indent=2, default=str), encoding="utf-8")
    audit.log("reject", rejected_by, change_set=change_set_id, why=why)
    return cs
