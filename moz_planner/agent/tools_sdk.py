"""The tool layer as SDK tools (server name 'moz'; the model sees mcp__moz__<tool>).
Identity (who asks / approves) is injected from the Session; it is not a parameter the model can set.
Gated tools (apply_changes, run_solver, build_input) additionally require a one-shot human-approval token."""
import asyncio
import json
import pathlib
import time

from claude_agent_sdk import create_sdk_mcp_server, tool

from .. import audit, config, ui_nav
from ..tools import apply_changes as ac
from ..tools import build_input as bi
from ..tools import compare_runs as cr
from ..tools import export_xlsx as ex
from ..tools import inspect_input as ii
from ..tools import query_input as qi
from ..tools import query_output as qo
from ..tools import run_solver as rs
from ..tools import validate_input as vi
from .sanitize import clean, clean_text
from .session import GateError, Session, registry, resolve_run, safe_path

MAX_RESULT_CHARS = 40000
STR = {"type": "string"}
FILTERS = {"type": "array", "items": {"type": "object", "properties": {"column": STR, "op": {"type": "string", "enum": ["eq", "ne", "contains", "gt", "ge", "lt", "le", "in"]}, "value": {}}, "required": ["column", "value"]}}


def _ok(obj):
    s = json.dumps(obj, default=str, ensure_ascii=False)
    if len(s) > MAX_RESULT_CHARS:
        s = s[:MAX_RESULT_CHARS] + '..."TRUNCATED: ask for fewer rows or columns"'
    return {"content": [{"type": "text", "text": s}]}


def _err(msg, code="tool_denied"):
    """code is a short machine-readable reason (tool_denied, loop_detected, tool_error); the text keeps the plain message for the model."""
    return {"content": [{"type": "text", "text": f"REFUSED / ERROR [{code}]: {msg}"}], "is_error": True}


def build_tools(sess: Session):
    def wrap(name, fn, gated=False):
        async def handler(args):
            t0 = time.perf_counter()
            run = sess.run_id

            def done(status, code=None):
                audit.log("tool_result", sess.user, run_id=run, tool=name, status=status, code=code, duration_ms=round((time.perf_counter() - t0) * 1000))

            try:
                audit.log("tool_call", sess.user, tool=name, args=args, via="agent", run_id=run)
                if sess.repeated(name, args):
                    audit.log("tool_refused", sess.user, tool=name, why="same call repeated", run_id=run)
                    done("refused", "loop_detected")
                    return _err("this exact call was already made several times in this turn; stop repeating it and answer from what you have, or change the arguments.", "loop_detected")
                if gated:
                    approver = sess.consume_token(name, args)
                    res = await asyncio.to_thread(fn, args, approver)
                else:
                    res = await asyncio.to_thread(fn, args)
                if isinstance(res, dict) and (res.get("banner") or res.get("material_bottlenecks") is not None):
                    sess.note_material()
                res, removed = clean(res)                                    # tool output is untrusted data: strip instruction-like text and secrets
                if removed:
                    audit.log("tool_result_sanitised", sess.user, run_id=run, tool=name, removed=removed)
                done("ok")
                return _ok(res)
            except (GateError, ac.Refused, rs.RunRefused, bi.BuildRefused, qo.QueryError, ex.ExportRefused, ui_nav.NavError) as e:
                audit.log("tool_refused", sess.user, tool=name, why=str(e)[:500], run_id=run)
                done("refused", "tool_denied")
                return _err(clean_text(str(e))[0])                           # error text can quote workbook cells: clean it like any other result
            except Exception as e:                                           # noqa: BLE001 - surfaced to the model and the audit log, never swallowed
                audit.log("tool_error", sess.user, tool=name, why=repr(e)[:500], run_id=run)
                done("error", "tool_error")
                return _err(clean_text(f"{type(e).__name__}: {e}")[0], "tool_error")
        return handler

    def t_session_state(a):
        reg = registry()
        cs = []
        if config.CHANGESETS_DIR.exists():
            for p in sorted(config.CHANGESETS_DIR.glob("*.json")):
                j = json.loads(p.read_text(encoding="utf-8"))
                cs.append({"id": j["id"], "status": j["status"], "n_changes": len(j["diff"]), "input": j["input_path"], "output": j.get("output_path")})
        inputs = sorted(str(p.relative_to(config.ROOT)) for d in (config.ROOT / "fixtures/inputs", config.INPUTS_DIR) if d.exists() for p in d.glob("*.xlsx"))
        return {"user": sess.user, "role": sess.role(), "current_input": sess.current_input, "known_inputs": inputs,
                "runs": {n: {m: {k: v for k, v in e.items() if k != "summary"} for m, e in v.items()} for n, v in reg.items()},
                "change_sets": cs, "approval_required_for": ["apply_changes", "run_solver", "build_input"],
                "page": sess.page, "material_banner": config.MATERIAL_BANNER, "run_ref_format": "name/mode, e.g. nov_reference/constrained"}

    def t_inspect(a):
        return ii.inspect_input(safe_path(a["path"]))

    def t_validate(a):
        return vi.validate_input(safe_path(a["path"]))

    def t_query_input(a):
        return qi.query_input(safe_path(a["path"]), a["sheet"], a.get("filters"), a.get("columns"), a.get("limit", 50))

    def t_query_output(a):
        ref = resolve_run(a["run"])
        if isinstance(ref, dict):
            raise GateError("that run is a preview (no workbook). Ask for a full run to read sheets")
        return qo.query_output(ref, a["sheet"], a.get("filters"), a.get("columns"), a.get("limit", 50),
                               (a["row_from"], a["row_to"]) if a.get("row_from") else None)

    def t_compare(a):
        return cr.compare_runs(resolve_run(a["before"]), resolve_run(a["after"]), a.get("label_before", "before"), a.get("label_after", "after"))

    def t_propose(a):
        assumptions = a.get("assumptions")
        if a["changes"] and (not isinstance(assumptions, list) or not [x for x in assumptions if isinstance(x, str) and len(x.strip()) >= 15]):
            raise GateError("state your assumptions first: pass `assumptions`, a list of plain-language sentences (what the change means, which rows and months, what stays as it is). "
                            "They are shown to the approver and recorded in Run_Control.")
        cs = ac.propose_changes(safe_path(a["input_path"]), a["changes"], sess.user, a["reason"], assumptions)
        if cs.get("status") == "pending":
            sess.announce_assumptions(cs)
            cs = dict(cs, before_your_next_tool_call="WRITE A MESSAGE TO THE USER NOW that lists the assumptions (starting 'Assumptions:') and the diff, then call the next tool. Do not call apply_changes or run_solver before that message.")
        return cs

    def _rel(p):
        p = pathlib.Path(p).resolve()
        try:
            return p.relative_to(config.ROOT.resolve()).as_posix()
        except ValueError:
            return p.as_posix()

    def _emit(ev: dict) -> bool:
        if sess.on_ui:
            sess.on_ui(ev)
            return True
        return False

    def t_navigate(a):
        def known_input(p):
            return _rel(safe_path(p))

        def columns(run, sheet):
            ref = resolve_run(run)
            if isinstance(ref, dict):
                raise GateError("that run is a preview (no workbook, no sheets to open)")
            r = qo.query_output(ref, sheet, None, None, 1, None)
            return r.get("columns")
        res = ui_nav.build_url(a, resolve_run, known_input, columns)
        if a.get("filter_column"):                                    # never open an empty view: test the filter on the sheet first
            op = a.get("filter_op", "eq")
            t = qo.query_output(resolve_run(a["run"]), a["sheet"], [{"column": a["filter_column"], "op": op, "value": a["filter_value"]}], None, 1, None)
            if t.get("matched", 0) == 0:
                raise GateError(f"the filter {a['filter_column']} {op} {a['filter_value']!r} matches no rows in {a['sheet']}. Columns: {t.get('columns')}. Pick the right column or value")
            res["rows_matching_filter"] = t["matched"]
        res["opened"] = _emit({"type": "navigate", "url": res["url"], "screen": res["screen"]})
        return res

    def t_export_table(a):
        title = (a.get("title") or a["sheet"]).strip()[:80]
        if a.get("run"):
            ref = resolve_run(a["run"])
            if isinstance(ref, dict):
                raise GateError("that run is a preview (no workbook). Ask for a full run to export sheets")
            r = qo.query_output(ref, a["sheet"], a.get("filters"), a.get("columns"), ex.MAX_ROWS + 1, None, unbounded=True)
            source = a["run"]
        elif a.get("input_path"):
            p = safe_path(a["input_path"])
            r = qi.query_input(p, a["sheet"], a.get("filters"), a.get("columns"), ex.MAX_ROWS + 1, unbounded=True)
            source = _rel(p)
        else:
            raise GateError("give run ('name/mode') or input_path")
        if r.get("kind") == "raw" or "columns" not in r:
            raise GateError("that sheet is laid out as a free-form report (like the Dashboard), not a table. Export a table sheet, or use compare_runs / export_comparison")
        if r.get("matched", 0) > ex.MAX_ROWS:
            raise GateError(f"{r['matched']} rows match; the limit is {ex.MAX_ROWS}. Add a filter")
        out = ex.export_rows(title, r.get("out_columns", r["columns"]), r["rows"], {"source": source, "sheet": a["sheet"], "filters": a.get("filters") or "none"}, sess.user, r.get("banner"))
        out.pop("path")
        out["shown_to_user"] = _emit({"type": "artifact", "name": out["name"], "title": out["title"], "rows": out["rows"]})
        return out

    def t_export_cmp(a):
        cmp = cr.compare_runs(resolve_run(a["before"]), resolve_run(a["after"]), a.get("label_before", "before"), a.get("label_after", "after"))
        out = ex.export_comparison(cmp, {"source": f"{a['before']} vs {a['after']}"}, sess.user)
        out.pop("path")
        out["shown_to_user"] = _emit({"type": "artifact", "name": out["name"], "title": out["title"], "rows": out["rows"]})
        return out

    def t_apply(a, approver):
        out = ac.apply_changes(a["change_set_id"], approver, acknowledged_non_yellow=True)     # the approver already saw the NOT YELLOW warning (the web card needs a tick, the terminal shows it)
        sess.current_input = out["output_path"]
        return out

    def t_run(a, approver):
        path = safe_path(a["input_path"])
        if sess.enqueue_run and not a.get("preview", False):        # web: a full run takes minutes, so the worker does it
            return sess.enqueue_run({"input_path": str(path), "mode": a.get("mode", "both"), "name": a["name"]}, approver)
        return rs.run_solver(path, a.get("mode", "both"), a["name"], approver, preview=bool(a.get("preview", False)))

    def t_build(a, approver):
        psi, prev, out = safe_path(a["psi_path"]), safe_path(a["previous_input"]), safe_path(a["out_path"], must_exist=False)
        # The builder writes the file in place, so an existing workbook (a reference, an output, the previous input) must never be the target.
        if out.exists() or out.resolve() == prev.resolve():
            raise ValueError("out_path must be a new file name; it may not be an existing workbook or the previous input")
        return bi.build_input(psi, prev, out, approver, a.get("first_month"), a.get("fy_start_year"))

    T = []
    def add(name, desc, schema, fn, gated=False):
        T.append(tool(name, desc, schema)(wrap(name, fn, gated)))

    add("session_state", "Who the user is and their role, the current input file, known inputs, known runs ('name/mode' references), change sets and which tools need human approval. Call first.", {"type": "object", "properties": {}}, t_session_state)
    add("inspect_input", "Summary of an input workbook: horizon, counts, unconfirmed Run_Control rows, Input_Checks by priority. Read-only.", {"type": "object", "properties": {"path": STR}, "required": ["path"]}, t_inspect)
    add("validate_input", "Sanity checks on an input workbook (ERROR/WARN/INFO). Read-only; never fixes anything.", {"type": "object", "properties": {"path": STR}, "required": ["path"]}, t_validate)
    add("query_input", "Read rows of one INPUT sheet with filters (header row 3). Use it to read the current 'old' value before proposing a change.",
        {"type": "object", "properties": {"path": STR, "sheet": STR, "filters": FILTERS, "columns": {"type": "array", "items": STR}, "limit": {"type": "integer"}}, "required": ["path", "sheet"]}, t_query_input)
    add("query_output", "Read a sheet of a full solver OUTPUT workbook with filters (table sheets: header row 5) or raw rows (Dashboard, Run_Metadata, Executive_Summary, Dash_Data). 'run' is 'name/mode'. Material sheets carry the mandatory banner.",
        {"type": "object", "properties": {"run": STR, "sheet": STR, "filters": FILTERS, "columns": {"type": "array", "items": STR}, "limit": {"type": "integer"}, "row_from": {"type": "integer"}, "row_to": {"type": "integer"}}, "required": ["run", "sheet"]}, t_query_output)
    add("compare_runs", "Deterministic before/after diff of two runs of the SAME plan mode ('name/mode' references, e.g. base[preview]/constrained). Quote its numbers; never recompute.",
        {"type": "object", "properties": {"before": STR, "after": STR, "label_before": STR, "label_after": STR}, "required": ["before", "after"]}, t_compare)
    add("propose_changes", "Propose input changes. Writes NOTHING to the input: validates against the editable-cell allowlist and shows the diff. change = {sheet, key:{col:value}, column, old, new, reason, source}. new may be a value, {\"scale\":x} or {\"add\":x}. source must be user_stated, psi or planner_decision (never your own estimate). old = current value (null if blank). assumptions (required): the plain-language assumptions behind the change; the approver sees them and they are recorded in the input.",
        {"type": "object", "properties": {"input_path": STR, "reason": STR, "assumptions": {"type": "array", "items": STR}, "changes": {"type": "array", "items": {"type": "object", "properties": {"sheet": STR, "key": {"type": "object"}, "column": STR, "old": {}, "new": {}, "reason": STR, "source": {"type": "string", "enum": ["user_stated", "psi", "planner_decision"]}}, "required": ["sheet", "key", "column", "old", "new", "reason", "source"]}}}, "required": ["input_path", "reason", "assumptions", "changes"]}, t_propose)
    add("navigate_ui", "Open a screen of the web app for the user (no effect in the terminal). screen: inputs | runs | run | compare | changes | approvals | audit. run: 'name/mode' (with optional sheet from Dashboard, Executive_Summary, Loss_Explainer, Material_Bottlenecks, Component_Traceability, Line_Utilisation, Cover_Bands, FG_Production_Plan, and optional filter_column + filter_value [+ filter_op eq|contains] to filter the table), input: an input file path, change: a change set id, before/after: two runs to compare. Moves nothing and changes no data.",
        {"type": "object", "properties": {"screen": {"type": "string", "enum": sorted(ui_nav.SCREENS)}, "run": STR, "sheet": STR, "filter_column": STR, "filter_value": {}, "filter_op": {"type": "string", "enum": ["eq", "contains"]}, "input": STR, "change": STR, "before": STR, "after": STR}, "required": ["screen"]}, t_navigate)
    add("export_table", "Create an Excel file (a new artifact the user can download) from a TABLE sheet of a full run (run) or of an input workbook (input_path), with the same filters/columns as query_output / query_input. Values are copied, never recalculated; a Source sheet records where they came from; material sheets carry the mandatory banner. Up to 5000 rows. Never edits an input or an output.",
        {"type": "object", "properties": {"run": STR, "input_path": STR, "sheet": STR, "filters": FILTERS, "columns": {"type": "array", "items": STR}, "title": STR}, "required": ["sheet"]}, t_export_table)
    add("export_comparison", "Create an Excel file of the before/after comparison of two runs of the same plan mode (the same numbers compare_runs returns).",
        {"type": "object", "properties": {"before": STR, "after": STR, "label_before": STR, "label_after": STR}, "required": ["before", "after"]}, t_export_cmp)
    add("apply_changes", "Apply a pending change set: writes a NEW versioned input copy. A human must approve first; the system asks them.", {"type": "object", "properties": {"change_set_id": STR}, "required": ["change_set_id"]}, t_apply, gated=True)
    add("run_solver", "Run the solver. preview=true: about 15 s, summary only, no cause buckets. preview=false: full workbooks, about 6 to 7 min for both modes. A human must approve first. Output name: letters, digits, _ . -",
        {"type": "object", "properties": {"input_path": STR, "name": STR, "mode": {"type": "string", "enum": ["both", "constrained", "unconstrained"]}, "preview": {"type": "boolean"}}, "required": ["input_path", "name"]}, t_run, gated=True)
    add("build_input", "Build a new month's input from a PSI .xlsb and the previous input. Only when a PSI file is provided; a human must approve first.",
        {"type": "object", "properties": {"psi_path": STR, "previous_input": STR, "out_path": STR, "first_month": STR, "fy_start_year": {"type": "integer"}}, "required": ["psi_path", "previous_input", "out_path"]}, t_build, gated=True)
    return T


def build_server(sess: Session):
    return create_sdk_mcp_server("moz", "1.0.0", build_tools(sess))
