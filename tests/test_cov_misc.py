"""ui_nav, export_xlsx, session approval texts, the SDK tool handlers' refusal paths, the audit lock, config and inspect_input edge cases."""
import asyncio
import json
import os
import threading
import time

import openpyxl
import pytest

from conftest import NOV_IN, REF_CO
from cov_helpers import base, write
from moz_planner import audit, config, ui_nav
from moz_planner.agent import tools_sdk
from moz_planner.agent.session import GateError, Session, safe_path
from moz_planner.tools import export_xlsx as ex
from moz_planner.tools import inspect_input as ii


# ---------- ui_nav ----------
def ok(ref):
    return None


def nav(**a):
    return ui_nav.build_url(a, ok, lambda p: "rel/" + p, lambda run, sheet: ["Priority", "Item"])


def test_clean_page_drops_anything_unexpected():
    assert ui_nav.clean_page(None) is None and ui_nav.clean_page("x") is None and ui_nav.clean_page({"path": "/evil"}) is None
    page = ui_nav.clean_page({"path": "/runs", "params": {"run": "a/b", "Bad Key": "x", "k": "x" * 201, "c": "a\x01b", "n": 5, **{f"p{i}": "v" for i in range(10)}}})
    assert page["path"] == "/runs" and page["params"]["run"] == "a/b" and "Bad Key" not in page["params"] and "k" not in page["params"] and "c" not in page["params"] and "n" not in page["params"]
    assert ui_nav.clean_page({"path": "/runs", "params": "no"}) == {"path": "/runs", "params": {}}


def test_describe_page():
    assert ui_nav.describe_page(None) == ""
    assert "'runs' screen with run=a/b" in ui_nav.describe_page({"path": "/runs", "params": {"run": "a/b"}})
    assert "screen" in ui_nav.describe_page({"path": "/audit", "params": {}}) and "with" not in ui_nav.describe_page({"path": "/audit", "params": {}}).split("screen")[1].split(".")[0]


def test_build_url_valid_screens():
    assert nav(screen="runs")["url"] == "/runs"
    assert nav(screen="run", run="a/b", sheet="Loss_Explainer", filter_column="Item", filter_value="x", filter_op="contains")["url"] == "/run?run=a%2Fb&sheet=Loss_Explainer&fcol=Item&fval=x&fop=contains"
    assert nav(screen="run", run="a/b")["url"] == "/run?run=a%2Fb"
    assert nav(screen="inputs", input="p.xlsx")["url"] == "/inputs?input=rel%2Fp.xlsx"
    assert nav(screen="changes", change="20261204-101010-abcdef")["url"].startswith("/changes?change=2026")
    assert nav(screen="changes")["url"] == "/changes"
    assert nav(screen="compare", before="a/b", after="c/d")["url"] == "/compare?before=a%2Fb&after=c%2Fd"
    assert nav(screen="compare")["url"] == "/compare"


@pytest.mark.parametrize("args,msg", [
    ({"screen": "evil"}, "unknown screen"),
    ({"screen": "run", "sheet": "Dashboard"}, "a sheet needs a run"),
    ({"screen": "run", "run": "a/b", "sheet": "IN_BOM"}, "shows these sheets"),
    ({"screen": "run", "run": "a/b", "filter_column": "x", "filter_value": 1}, "needs a run and a sheet"),
    ({"screen": "run", "run": "a/b", "sheet": "Dashboard", "filter_column": "", "filter_value": "x"}, "needs filter_column and filter_value"),
    ({"screen": "run", "run": "a/b", "sheet": "Dashboard", "filter_column": "Item", "filter_value": ""}, "needs filter_column and filter_value"),
    ({"screen": "run", "run": "a/b", "sheet": "Dashboard", "filter_column": "Item", "filter_value": "x", "filter_op": "gt"}, "must be eq or contains"),
    ({"screen": "run", "run": "a/b", "sheet": "Dashboard", "filter_column": "Nope", "filter_value": "x"}, "not a column"),
    ({"screen": "run", "run": "a/b", "sheet": "Dashboard", "filter_column": "Item", "filter_value": "x" * 201}, "too long"),
    ({"screen": "run", "run": "a/b", "sheet": "Dashboard", "filter_column": "Item", "filter_value": "a\x00"}, "too long"),
    ({"screen": "changes", "change": "../x"}, "not a change set id"),
    ({"screen": "compare", "before": "a/b"}, "both before and after"),
])
def test_build_url_refusals(args, msg):
    with pytest.raises(ui_nav.NavError, match=msg):
        nav(**args)


def test_build_url_without_a_column_checker_trusts_the_filter():
    r = ui_nav.build_url({"screen": "run", "run": "a/b", "sheet": "Dashboard", "filter_column": "Any", "filter_value": 0}, ok, ok)
    assert "fcol=Any" in r["url"] and "fval=0" in r["url"]
    assert "terminal" in r["note"]


# ---------- export_xlsx ----------
def test_export_rows_text_that_looks_like_a_formula_stays_text(sandbox):
    out = ex.export_rows("T", ["a", "b"], [{"a": "=1+1", "b": object()}, {"a": "-x", "b": None}], {"source": "s", "sheet": "S"}, "valter", "BANNER")
    wb = openpyxl.load_workbook(out["path"])
    ws = wb["Data"]
    assert ws["A1"].value == "BANNER" and ws["A4"].value == "=1+1" and ws["A4"].data_type == "s" and ws["B4"].value.startswith("<object")
    assert wb["Source"]["B1"].value == "T" and ex.list_artifacts()[0]["name"] == out["name"]


def test_export_rows_refuses_empty_and_too_many(sandbox, monkeypatch):
    with pytest.raises(ex.ExportRefused, match="nothing to export"):
        ex.export_rows("T", ["a"], [], {}, "valter")
    monkeypatch.setattr(ex, "MAX_ROWS", 2)
    with pytest.raises(ex.ExportRefused, match="too many rows"):
        ex.export_rows("T", ["a"], [{"a": 1}] * 3, {}, "valter")


def test_export_comparison_sheets_and_refusal(sandbox):
    cmp = {"labels": ["b", "a"], "headline": "H", "note": "N", "sources": ["x", "y"],
           "fill_pct": {"b": 1, "a": 2, "delta_points": 1}, "demand_total": {"b": 1, "a": 1, "delta": 0}, "production_total": {"b": 1, "a": 1, "delta": 0},
           "shortfall_total": {"b": 1, "a": 1, "delta": 0}, "overtime_person_hours": {"b": None, "a": None, "delta": None},
           "lost_by_cause": {"lost_rm_pm": {"b": 1, "a": 0, "delta": -1}}, "additional_mp_peak": {"BML": {"b": 1, "a": 2, "delta": 1}},
           "by_month": {"Dec": {"lost": {"b": 1, "a": 0, "delta": -1}}}, "skus_at_zero_days": {"Dec": {"b": 2, "a": 1}},
           "sku_lost_units_top_changes": [{"country": "MOZ", "sku": "1", "b": 5, "a": 1, "delta": -4}],
           "material_bottlenecks": {"new": {"C1": {"d": 1}}, "cleared": {}, "still_limiting": {"C2": {"b": 1}}}}
    out = ex.export_comparison(cmp, {"source": "x vs y"}, "valter")
    wb = openpyxl.load_workbook(out["path"])
    assert wb.sheetnames == ["Summary", "SKU_lost_units_top_changes", "Material_bottlenecks", "Source"] and wb["Summary"]["A1"].value == "H" and wb["Summary"]["A2"].value == "N"
    assert wb["Material_bottlenecks"]["A4"].value == "new" and wb["SKU_lost_units_top_changes"]["E2"].value == -4
    bare = dict(cmp, sku_lost_units_top_changes=[], material_bottlenecks=None, note=None)
    assert openpyxl.load_workbook(ex.export_comparison(bare, {}, "valter")["path"]).sheetnames == ["Summary", "Source"]
    with pytest.raises(ex.ExportRefused, match="plan modes differ"):
        ex.export_comparison({"error": "plan modes differ"}, {}, "valter")


# ---------- session ----------
def test_safe_path_rules():
    with pytest.raises(GateError, match=r"only .xlsx"):
        safe_path(config.ROOT / "fixtures" / "inputs" / "notes.txt")
    with pytest.raises(GateError, match="file not found"):
        safe_path("fixtures/inputs/missing.xlsx")
    assert safe_path("fixtures/inputs/missing.xlsx", must_exist=False).name == "missing.xlsx"


def test_describe_texts_and_gate_messages(sandbox):
    s = Session("punyadeep", str(NOV_IN))
    assert "BUILD input from PSI p.xlsb + previous q.xlsx -> o.xlsx" in s.describe("build_input", {"psi_path": "p.xlsb", "previous_input": "q.xlsx", "out_path": "o.xlsx"})
    assert s.describe("other", {"a": 1}) == "other {'a': 1}"
    assert "FULL run" in s.describe("run_solver", {"input_path": "i", "name": "n"}) and "PREVIEW" in s.describe("run_solver", {"preview": True})
    with pytest.raises(GateError, match="unknown change set"):
        s.describe("apply_changes", {"change_set_id": "zz"})
    s.announce_assumptions({"id": "x", "assumptions": []})                 # nothing to announce
    assert not s.assumptions_told()
    notes = []
    s2 = Session("valter", str(NOV_IN), on_notice=notes.append)
    s2.announce_assumptions({"id": "c1", "requested_by": "valter", "assumptions": ["a"], "non_yellow": 2,
                             "diff": [{"sheet": "S", "cell": "A1", "column": "C", "key": {}, "old": 1, "new": 2, "source": "psi", "yellow": False}]})
    assert "2 of these cells are outside the planner's yellow cells" in notes[0] and "NOT YELLOW" in notes[0]
    web = Session("valter", str(NOV_IN), approval_mode="web")
    assert web.request_approval("run_solver", {})[1].startswith("No approver channel")
    with pytest.raises(GateError, match="no human approval"):
        s.consume_token("run_solver", {})


def test_auto_demo_and_unwired_terminal_approval(sandbox, capsys):
    demo = Session("punyadeep", str(NOV_IN), approval_mode="auto_demo")
    ok_, _ = demo.request_approval("run_solver", {"input_path": "i", "name": "n"})
    assert ok_ and "AUTO-APPROVED" in capsys.readouterr().out and audit.read(event="approval")[-1]["approval_mode"] == "auto_demo"
    term = Session("punyadeep", str(NOV_IN))
    assert term.request_approval("run_solver", {"input_path": "i", "name": "n"})[0] is False


# ---------- SDK tool handlers ----------
def handlers(sess):
    return {t.name: t.handler for t in tools_sdk.build_tools(sess)}


def call(h, args):
    r = asyncio.run(h(args))
    return r.get("is_error", False), r["content"][0]["text"]


def test_session_state_lists_change_sets_inputs_and_runs(sandbox):
    from conftest import DEC_SYN
    sess = Session("valter", str(NOV_IN))
    from moz_planner.tools import apply_changes as ac
    wb = write(sandbox.parent, base())
    cs = ac.propose_changes(wb, [{"sheet": "Material_Master", "key": {"Component": 7001}, "column": "Lead_Time_Days", "old": 30, "new": 31, "reason": "r", "source": "psi"}], "valter", "r")
    err, txt = call(handlers(sess)["session_state"], {})
    st = json.loads(txt)
    assert not err and st["change_sets"][0]["id"] == cs["id"] and st["role"] == "planner" and "nov_reference" in st["runs"]
    assert any(p.endswith(DEC_SYN.name) for p in st["known_inputs"])


def test_tool_errors_truncation_and_preview_refusals(sandbox, monkeypatch):
    from moz_planner.tools import query_input as qi
    h = handlers(Session("valter", str(NOV_IN)))
    monkeypatch.setattr(qi, "query_input", lambda *a, **k: 1 / 0)
    err, txt = call(h["query_input"], {"path": str(NOV_IN), "sheet": "BOM"})
    assert err and "ZeroDivisionError" in txt and audit.read(event="tool_error")
    big = tools_sdk._ok({"x": "y" * (tools_sdk.MAX_RESULT_CHARS + 10)})["content"][0]["text"]
    assert big.endswith('TRUNCATED: ask for fewer rows or columns"')
    d = config.OUTPUTS_DIR / "pv"
    d.mkdir(parents=True)
    summ = {"source": "preview", "plan_mode": "CONSTRAINED"}
    (d / "manifest_preview.json").write_text(json.dumps({"input": str(NOV_IN), "seconds": 1, "summaries": {"constrained": summ}, "outputs": {}}), encoding="utf-8")
    ref = "pv[preview]/constrained"
    for tool, args in (("query_output", {"run": ref, "sheet": "Dashboard"}), ("export_table", {"run": ref, "sheet": "Loss_Explainer"}),
                       ("navigate_ui", {"screen": "run", "run": ref, "sheet": "Loss_Explainer", "filter_column": "SKU Code", "filter_value": "1"})):
        err, txt = call(h[tool], args)
        assert err and "preview" in txt, tool


def test_compare_export_and_table_limits(sandbox, monkeypatch):
    h = handlers(Session("valter", str(NOV_IN)))
    err, txt = call(h["compare_runs"], {"before": "nov_reference/constrained", "after": "nov_reference/constrained", "label_before": "a", "label_after": "b"})
    assert not err and json.loads(txt)["labels"] == ["a", "b"]
    monkeypatch.setattr(ex, "MAX_ROWS", 2)
    err, txt = call(h["export_table"], {"run": "nov_reference/constrained", "sheet": "Loss_Explainer"})
    assert err and "rows match; the limit is 2" in txt
    err, txt = call(h["export_table"], {"sheet": "Loss_Explainer"})
    assert err and "give run" in txt
    err, txt = call(h["query_input"], {"path": str(NOV_IN), "sheet": "Nope"})
    assert err and "no input sheet" in txt


def test_gated_tools_use_the_approvers_name_and_the_queue(sandbox, monkeypatch):
    from moz_planner.tools import build_input as bi
    from moz_planner.tools import run_solver as rs
    sess = Session("valter", str(NOV_IN), enqueue_run=lambda params, approver: {"queued": params["name"], "by": approver})
    h = handlers(sess)
    full = {"input_path": str(NOV_IN), "name": "q1"}
    sess.tokens[sess.key("run_solver", full)] = (time.time(), "punyadeep")
    assert json.loads(call(h["run_solver"], full)[1]) == {"queued": "q1", "by": "punyadeep"}
    monkeypatch.setattr(rs, "run_solver", lambda path, mode, name, approver, preview=False: {"kind": "preview", "by": approver, "preview": preview})
    prev = {"input_path": str(NOV_IN), "name": "q2", "preview": True}
    sess.tokens[sess.key("run_solver", prev)] = (time.time(), "punyadeep")
    assert json.loads(call(h["run_solver"], prev)[1])["preview"] is True
    monkeypatch.setattr(bi, "build_input", lambda psi, prev_, out, approver, fm, fy: {"approver": approver, "fm": fm, "fy": fy})
    b = {"psi_path": str(NOV_IN), "previous_input": str(NOV_IN), "out_path": str(config.INPUTS_DIR / "new.xlsx"), "first_month": "Jan", "fy_start_year": 2027}
    sess.tokens[sess.key("build_input", b)] = (time.time(), "punyadeep")
    assert json.loads(call(h["build_input"], b)[1]) == {"approver": "punyadeep", "fm": "Jan", "fy": 2027}
    assert tools_sdk.build_server(sess) is not None


# ---------- audit lock ----------
def test_a_stale_lock_is_removed_and_a_fresh_one_times_out(sandbox):
    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    lock = config.AUDIT_FILE.with_suffix(".lock")
    lock.write_text("x")
    os.utime(lock, (time.time() - 100, time.time() - 100))
    with audit._lock(timeout_s=0.05):
        assert lock.exists()
    assert not lock.exists()
    lock.write_text("x")
    stop = threading.Event()

    def keep_fresh():                      # a live writer keeps touching its lock
        while not stop.is_set():
            os.utime(lock, None)
            time.sleep(0.01)
    t = threading.Thread(target=keep_fresh)
    t.start()
    try:
        with pytest.raises(TimeoutError, match="locked"), audit._lock(timeout_s=0.2):
            pass
    finally:
        stop.set()
        t.join()
        lock.unlink(missing_ok=True)


def test_audit_read_filters_and_blank_lines(sandbox):
    audit.log("a", "u")
    audit.log("b", "u")
    with open(config.AUDIT_FILE, "a", encoding="utf-8") as f:
        f.write("\n")
    assert [e["event"] for e in audit.read(event="b")] == ["b"] and len(audit.read(last=1)) == 1 and audit._last_hash() == audit.read()[-1]["hash"]
    assert audit.verify() == (True, "ok")


# ---------- config ----------
def test_policy_defaults_without_a_policy_file_and_sha_sums_with_blank_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    assert config.policy() == {"allow_self_approval": False, "approval_timeout_s": 900}
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "policy.json").write_text('{"approval_timeout_s": 5}', encoding="utf-8")
    assert config.policy()["approval_timeout_s"] == 5
    monkeypatch.undo()
    d = tmp_path / "solver"
    d.mkdir()
    f = d / "s.py"
    f.write_text("print(1)", encoding="utf-8")
    (d / "SHA256SUMS").write_text(f"\n{config.sha256_file(f)} *s.py\n\n", encoding="utf-8")
    monkeypatch.setattr(config, "SOLVER_DIR", d)
    monkeypatch.setattr(config, "SOLVER_FILE", f)
    assert config.solver_pinned_ok()[0] is True
    assert config.editable_rule("Nope", "x") is None and config.editable_rule("BOM", "Qty") is None


# ---------- inspect_input ----------
def test_inspect_of_a_workbook_without_demand_forecast_stops_early(tmp_path):
    S = base()
    del S["Demand_Forecast"]
    out = ii.inspect_input(write(tmp_path, S))
    assert out["missing_sheets"] == ["Demand_Forecast"] and "horizon" not in out
    assert out["sheets"]["BOM"] == {"rows": 2, "cols": 4}


def test_real_reference_is_not_an_input(sandbox):
    assert ii.inspect_input(REF_CO)["missing_sheets"]
