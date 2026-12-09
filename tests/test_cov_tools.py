"""query_input, query_output, compare_runs and build_input: filter operators, caps, unreadable sheets, carry-forward checks and the builder wrapper,
on small crafted workbooks and a stand-in builder script (the real builder needs a PSI .xlsb that does not exist yet)."""
import json
import shutil
import sys

import openpyxl
import pytest

from cov_helpers import base, col, write
from moz_planner import audit, config
from moz_planner.tools import build_input as bi
from moz_planner.tools import compare_runs as cr
from moz_planner.tools import query_input as qi
from moz_planner.tools import query_output as qo


# ---------- filter operators ----------
@pytest.mark.parametrize("cell,op,val,expected", [
    ("Beira", "eq", "beira ", True), ("Beira", "eq", "BML", False),
    ("Beira", "ne", "BML", True), ("Beira", "ne", "beira", False),
    ("RM/PM shortage", "contains", "rm/pm", True), ("RM/PM shortage", "contains", "capacity", False),
    (7.0, "eq", 7, True), (None, "eq", "", True), (None, "ne", "x", True),
    ("b", "in", ["A", "B"], True), (3.0, "in", [3, 4], True), ("z", "in", [], False),
    (5, "gt", "4", True), (5, "gt", 5, False), (5, "ge", 5, True), (5, "lt", 6, True), (5, "le", 4, False),
    ("abc", "gt", 1, False), (None, "lt", 1, False), (5, "gt", "many", False),
])
def test_match_operators(cell, op, val, expected):
    assert qo._match(cell, op, val) is expected


def test_cap_halves_the_rows_until_the_reply_fits(monkeypatch):
    monkeypatch.setattr(qo, "MAX_CHARS", 2000)
    res = {"rows": [{"row": i, "text": "x" * 50} for i in range(200)], "returned": 200, "truncated": False}
    out = qo._cap(res)
    assert out["truncated"] is True and 1 <= out["returned"] < 200 and out["returned"] == len(out["rows"])
    assert len(json.dumps(out, default=str)) <= 2000


def test_cap_leaves_a_small_reply_alone():
    res = {"rows": [{"row": 1}], "returned": 1, "truncated": False}
    assert qo._cap(dict(res)) == res


# ---------- query_input ----------
@pytest.fixture()
def wb(tmp_path):
    S = base()
    S["Demand_Forecast"]["r"] += [[1003, "MOZ", 1, 1], [1004, "RSA", 2, 2], [None, "x", 9, 9]]       # the last row has no code: skipped
    return write(tmp_path, S)


def test_query_input_filters_columns_and_row_numbers(wb):
    r = qi.query_input(wb, "Demand_Forecast", [{"column": "Country", "op": "eq", "value": "moz"}], ["SAP_Code", "Dec 2026"])
    assert r["matched"] == 3 and r["returned"] == 3 and r["truncated"] is False and r["out_columns"] == ["SAP_Code", "Dec 2026"]
    assert r["rows"][0] == {"row": 4, "SAP_Code": 1001, "Dec 2026": 10} and r["header_row"] == 3
    assert r["columns"] == ["SAP_Code", "Country", "Dec 2026", "Jan 2027"]


def test_query_input_limit_truncates_and_unbounded_does_not_cap(wb):
    r = qi.query_input(wb, "Demand_Forecast", limit=2)
    assert r["returned"] == 2 and r["matched"] == 4 and r["truncated"] is True
    assert qi.query_input(wb, "Demand_Forecast", limit=0)["returned"] == 1                 # limit is at least 1
    big = qi.query_input(wb, "Demand_Forecast", limit=100000, unbounded=True)
    assert big["returned"] == 4 and big["truncated"] is False
    assert qi.query_input(wb, "Demand_Forecast", limit=0, unbounded=True)["returned"] == 1


def test_query_input_refuses_unknown_sheets_and_columns(wb):
    with pytest.raises(qo.QueryError, match="no input sheet 'Dashboard'"):
        qi.query_input(wb, "Dashboard")
    with pytest.raises(qo.QueryError, match="no column 'Nope' in Demand_Forecast"):
        qi.query_input(wb, "Demand_Forecast", [{"column": "Nope", "value": 1}])
    with pytest.raises(qo.QueryError, match="unknown column"):
        qi.query_input(wb, "Demand_Forecast", columns=["SAP_Code", "Nope"])


def test_query_input_default_operator_is_equality_and_filters_combine(wb):
    r = qi.query_input(wb, "Demand_Forecast", [{"column": "SAP_Code", "value": 1004}, {"column": "Country", "op": "ne", "value": "MOZ"}])
    assert r["matched"] == 1 and r["rows"][0]["row"] == 7


# ---------- query_output on a crafted output workbook ----------
@pytest.fixture()
def out_wb(tmp_path):
    wbk = openpyxl.Workbook()
    wbk.remove(wbk.active)
    cc = wbk.create_sheet("Concern_Center")
    for c, h in enumerate([None, "Priority", "Item", "Units"], 1):
        cc.cell(5, c, h)
    rows = [("P1", "alpha", 10), ("P2", "beta", 20), None, ("P1", "gamma", 30)]
    for i, r in enumerate(rows, 6):
        if r:
            for c, v in enumerate(r, 2):
                cc.cell(i, c, v)
    raw = wbk.create_sheet("Dashboard")
    raw["A1"], raw["C2"], raw["B70"] = "title", 5, "far"
    wbk.create_sheet("Material_Bottlenecks").cell(5, 2, "RM/PM Code")
    wbk.create_sheet("Odd_Sheet")["A1"] = "free layout, not a table sheet"
    p = tmp_path / "out.xlsx"
    wbk.save(p)
    return str(p)


def test_query_output_skips_blank_rows_and_reports_row_numbers(out_wb):
    r = qo.query_output(out_wb, "Concern_Center", [{"column": "Priority", "op": "eq", "value": "p1"}])
    assert r["kind"] == "table" and r["matched"] == 2 and [x["Item"] for x in r["rows"]] == ["alpha", "gamma"] and r["rows"][1]["row"] == 9
    assert qo.query_output(out_wb, "Concern_Center")["matched"] == 3 and "banner" not in r


def test_query_output_unknown_columns_in_the_selection_are_refused(out_wb):
    with pytest.raises(qo.QueryError, match=r"no column\(s\) \['Nope'\] in Concern_Center"):
        qo.query_output(out_wb, "Concern_Center", columns=["Item", "Nope"])


def test_query_output_numeric_filters_and_limit(out_wb):
    r = qo.query_output(out_wb, "Concern_Center", [{"column": "Units", "op": "ge", "value": 20}], ["Item"], limit=1)
    assert r["matched"] == 2 and r["returned"] == 1 and r["truncated"] is True and r["rows"] == [{"row": 7, "Item": "beta"}]


def test_query_output_raw_and_free_layout_sheets_come_back_as_rows_of_cells(out_wb):
    d = qo.query_output(out_wb, "Dashboard")
    assert d["kind"] == "raw" and d["row_range"] == [1, 60] and d["rows"] == [{"row": 1, "cells": {"A": "title"}}, {"row": 2, "cells": {"C": 5}}]
    far = qo.query_output(out_wb, "Dashboard", row_range=(70, 70))
    assert far["rows"] == [{"row": 70, "cells": {"B": "far"}}]
    assert qo.query_output(out_wb, "Odd_Sheet")["kind"] == "raw"
    assert qo.query_output(out_wb, "Material_Bottlenecks", [])["banner"] == config.MATERIAL_BANNER


def test_query_output_unbounded_keeps_every_row(out_wb):
    assert qo.query_output(out_wb, "Concern_Center", limit=1, unbounded=True)["returned"] == 1
    assert qo.query_output(out_wb, "Concern_Center", limit=99, unbounded=True)["returned"] == 3


# ---------- compare_runs on crafted summaries ----------
def summ(**over):
    s = {"source": "preview", "plan_mode": "CONSTRAINED", "fill_pct": 90.0, "demand_total": 1000.0, "production_total": 900.0, "shortfall_total": 100.0,
         "overtime_person_hours": 50.0, "lost_by_cause": None, "additional_mp_peak": {"BML": 3.0}, "horizon": ["Dec", "Jan"],
         "by_month": {"Dec": {"lost": 60.0, "production": 400.0}, "Jan": {"lost": 40.0, "production": 500.0}}, "skus_at_zero_days": {"Dec": 2, "Jan": 1}, "checks": None}
    s.update(over)
    return s


def test_compare_of_two_previews_reports_deltas_plants_months_and_the_headline():
    after = summ(fill_pct=92.5, shortfall_total=75.0, overtime_person_hours=None, additional_mp_peak={"BML": 5.0, "BEIRA": 1.0}, horizon=["Jan", "Feb"],
                 by_month={"Jan": {"lost": 30.0, "production": 520.0}, "Feb": {"lost": 45.0, "production": 100.0}}, skus_at_zero_days={"Jan": 0, "Feb": 4})
    c = cr.compare_runs(summ(), after, "base", "alt")
    assert c["labels"] == ["base", "alt"] and c["sources"] == ["preview", "preview"] and "note" in c
    assert c["fill_pct"] == {"base": 90.0, "alt": 92.5, "delta_points": 2.5}
    assert c["shortfall_total"]["delta"] == -25.0 and c["overtime_person_hours"]["delta"] is None
    assert c["additional_mp_peak"]["BML"] == {"base": 3.0, "alt": 5.0, "delta": 2.0} and c["additional_mp_peak"]["BEIRA"] == {"base": None, "alt": 1.0, "delta": None}
    assert c["months_compared"] == ["Jan"] and c["by_month"]["Jan"]["lost"] == {"base": 40.0, "alt": 30.0, "delta": -10.0}
    assert c["skus_at_zero_days"] == {"Jan": {"base": 1, "alt": 0}}
    assert c["headline"] == "Fill 90.00 % -> 92.50 % (+2.50 points); shortfall 100 -> 75 units (-25)."
    assert "checks_changed" not in c and "sku_lost_units_top_changes" not in c


def test_compare_lists_only_the_checks_that_changed():
    a, b = summ(checks={"C1": "PASS", "C2": "REVIEW", "C3": "PASS"}), summ(checks={"C1": "PASS", "C2": "FAIL", "C4": "PASS"})
    assert cr.compare_runs(a, b)["checks_changed"] == {"C2": ["REVIEW", "FAIL"], "C3": ["PASS", None], "C4": [None, "PASS"]}


def test_compare_with_cause_buckets_on_both_sides_has_cause_deltas_and_no_preview_note():
    lc = {"lost_rm_pm": 10.0, "lost_capacity": 5.0, "lost_data_other": 85.0}
    a, b = summ(source="output_workbook", lost_by_cause=lc, path="/nonexistent/a.xlsx"), summ(source="output_workbook", lost_by_cause=dict(lc, lost_rm_pm=4.0), path="/nonexistent/b.xlsx")
    c = cr.compare_runs(a, b)
    assert c["lost_by_cause"]["lost_rm_pm"]["delta"] == -6.0 and "note" not in c
    assert c["sku_lost_units_top_changes"] == [] and c["material_bottlenecks"] == {"new": {}, "cleared": {}, "still_limiting": {}}     # unreadable files are logged, not fatal


def loss_wb(tmp_path, name, losses, header=("Country", "SKU Code", "Lost Units"), bottlenecks=None):
    wbk = openpyxl.Workbook()
    wbk.remove(wbk.active)
    ws = wbk.create_sheet("Loss_Explainer")
    for c, h in enumerate(header, 1):
        ws.cell(5, c, h)
    for i, row in enumerate(losses, 6):
        for c, v in enumerate(row, 1):
            ws.cell(i, c, v)
    mb = wbk.create_sheet("Material_Bottlenecks")
    for c, h in enumerate(["RM/PM Code", "Description", "Released if Fixed Alone (units)"], 1):
        mb.cell(5, c, h)
    for i, row in enumerate(bottlenecks or [], 6):
        for c, v in enumerate(row, 1):
            mb.cell(i, c, v)
    p = tmp_path / name
    wbk.save(p)
    return str(p)


def test_compare_of_two_workbooks_lists_sku_loss_changes_and_bottleneck_movements(tmp_path):
    pa = loss_wb(tmp_path, "a.xlsx", [("MOZ", 111, 100.0), ("MOZ", "TXT-1", 5.0), ("RSA", 222, 50.0), ("MOZ", 333, "n/a"), ("MOZ", None, 9.0)],
                 bottlenecks=[(10010186, "ACRA3 #33", 500), ("PM-9", "carton", 10), (10010670, "bobbin", 70)])
    pb = loss_wb(tmp_path, "b.xlsx", [("MOZ", 111, 40.0), ("MOZ", "TXT-1", 5.2), ("RSA", 222, 50.0), ("MOZ", 444, 25.0)],
                 bottlenecks=[(10010186, "ACRA3 #33", 450), (10010999, "new one", 5)])
    a, b = summ(source="output_workbook", path=pa), summ(source="output_workbook", path=pb)
    c = cr.compare_runs(a, b, "A", "B")
    assert [(x["country"], x["sku"], x["delta"]) for x in c["sku_lost_units_top_changes"]] == [("MOZ", "111", -60.0), ("MOZ", "444", 25.0)]      # 0.2 is below the 0.5 floor, unchanged rows are not listed
    mb = c["material_bottlenecks"]
    assert set(mb["new"]) == {"10010999"} and set(mb["cleared"]) == {"PM-9", "10010670"}
    assert mb["still_limiting"] == {"10010186": {"A": 500, "B": 450, "description": "ACRA3 #33"}}


def test_unreadable_loss_and_bottleneck_sheets_are_empty_and_logged(tmp_path, caplog):
    bad = loss_wb(tmp_path, "bad.xlsx", [], header=("Country", "Lost Units", "Other"))              # no 'SKU Code' header
    with caplog.at_level("WARNING"):
        assert cr._sku_loss(bad) == {}
    assert "could not read" in caplog.text
    plain = tmp_path / "plain.xlsx"
    wbk = openpyxl.Workbook()
    wbk.active.title = "Other"
    wbk.save(plain)
    assert cr._sku_loss(str(plain)) == {} and cr._bottlenecks(str(plain)) == {}                    # sheets that are not there at all
    assert cr._bottlenecks(str(tmp_path / "missing.xlsx")) == {}


def test_top_bottlenecks_are_ordered_by_what_fixing_them_alone_releases(tmp_path):
    p = loss_wb(tmp_path, "mb.xlsx", [], bottlenecks=[("A", "a", 10), ("B", "b", "n/a"), ("C", "c", 300), ("D", "d", 20), (None, "skipped", 99)])
    top = cr.top_bottlenecks(p, 3)
    assert [r["code"] for r in top] == ["C", "D", "A"] and top[0] == {"code": "C", "description": "c", "released_if_fixed_alone": 300}
    assert len(cr.top_bottlenecks(p)) == 4


# ---------- build_input: carry-forward checks ----------
def planner_book(tmp_path, name, mutate=None):
    S = base()
    S["BOM"]["h"].append("To_Not_Constrain")
    S["BOM"]["r"][0].append("Y")
    S["BOM"]["r"][1].append(None)
    S["Line_Types"]["r"] = [["LT1"]]
    S["Material_Policy"]["r"].append(["Frozen_Month_Rule", "A"])
    if mutate:
        mutate(S)
    return str(shutil.move(write(tmp_path, S), tmp_path / name))


def errors(res, sev="ERROR"):
    return [f["message"] for f in res if f["severity"] == sev]


def test_carry_forward_is_clean_when_nothing_planner_owned_changed(tmp_path):
    a = planner_book(tmp_path, "a.xlsx")
    assert bi.verify_carry_forward(a, planner_book(tmp_path, "b.xlsx")) == []


def test_carry_forward_reports_each_kind_of_loss(tmp_path):
    def mutate(S):
        S["Plan_Policy"]["r"] = [["Safety_Stock_Days", 28]]                     # Cover_Band rows gone and Safety_Stock_Days changed
        S["Line_Types"]["r"] = [["LT2"]]                                        # planner-owned sheet differs
        i = col(S, "SKU_Master", "BML")
        S["SKU_Master"]["h"].pop(i)
        for r in S["SKU_Master"]["r"]:
            r.pop(i)
        S["Material_Policy"]["r"][1][1] = "B"                                   # a policy row (not the start date) changed
        S["Material_Policy"]["r"][0][1] = None                                  # the start date is allowed to change
    msgs = errors(bi.verify_carry_forward(planner_book(tmp_path, "prev.xlsx"), planner_book(tmp_path, "new.xlsx", mutate)))
    assert "Plan_Policy row Cover_Band_1_Days did not carry forward" in msgs
    assert "Plan_Policy Safety_Stock_Days: 30 -> 28" in msgs
    assert any(m.startswith("Line_Types differs") for m in msgs)
    assert "SKU_Master plant column BML is missing in the new input" in msgs
    assert not any("Plan_Start_Date" in m for m in msgs)


def test_carry_forward_material_policy_change_is_only_a_warning(tmp_path):
    new = planner_book(tmp_path, "n.xlsx", lambda S: S["Material_Policy"]["r"][1].__setitem__(1, "B"))
    res = bi.verify_carry_forward(planner_book(tmp_path, "p.xlsx"), new)
    assert errors(res) == [] and errors(res, "WARN") == ["Material_Policy Frozen_Month_Rule: 'A' -> 'B'"]


def test_carry_forward_not_constrain_markers_missing_or_fewer(tmp_path):
    prev = planner_book(tmp_path, "p.xlsx")
    gone = planner_book(tmp_path, "g.xlsx", lambda S: (S["BOM"]["h"].pop(), [r.pop() for r in S["BOM"]["r"]]))
    assert any("To_Not_Constrain column (1 markers in the previous input) is missing" in m for m in errors(bi.verify_carry_forward(prev, gone)))
    fewer = planner_book(tmp_path, "f.xlsx", lambda S: S["BOM"]["r"][0].__setitem__(4, None))
    assert any("markers fell from 1 to 0" in m for m in errors(bi.verify_carry_forward(prev, fewer)))
    none_before = planner_book(tmp_path, "nb.xlsx", lambda S: (S["BOM"]["h"].pop(), [r.pop() for r in S["BOM"]["r"]]))
    assert errors(bi.verify_carry_forward(none_before, gone)) == []                # nothing to lose when the previous input had no markers


# ---------- build_input: the wrapper around the builder ----------
FAKE_BUILDER = """import json, shutil, sys
psi, prev, out = sys.argv[1:4]
extra = sys.argv[4:]
if 'FAIL' in psi:
    sys.stderr.write('builder crashed: no PSI sheet')
    sys.exit(4)
shutil.copy(prev, out)
print(json.dumps({'psi': psi, 'extra': extra}))
"""


@pytest.fixture()
def builder(tmp_path, monkeypatch, sandbox):
    f = tmp_path / "fake_builder.py"
    f.write_text(FAKE_BUILDER, encoding="utf-8")
    monkeypatch.setattr(config, "BUILDER_FILE", f)
    return f


def test_build_runs_the_builder_then_verifies_carry_forward_and_validation(tmp_path, builder):
    prev = planner_book(tmp_path, "prev.xlsx")
    psi = tmp_path / "psi.xlsb"
    psi.write_bytes(b"x")
    out = tmp_path / "new_input.xlsx"
    res = bi.build_input(psi, prev, out, "punyadeep", "Jan", 2027)
    assert res["ok"] is True and res["carry_forward"] == [] and res["validation"]["ok"] is True and res["output"] == str(out.resolve())
    assert json.loads(res["builder_stdout"])["extra"] == ["--first-month", "Jan", "--fy-start-year", "2027"]
    assert [e["event"] for e in audit.read()][-2:] == ["build_start", "build_done"] and audit.read(event="build_done")[-1]["ok"] is True


def test_build_with_a_builder_that_loses_planner_content_is_not_ok(tmp_path, builder, monkeypatch):
    prev = planner_book(tmp_path, "prev.xlsx")
    lossy = tmp_path / "lossy.py"
    lossy.write_text("import sys, openpyxl\nwb = openpyxl.load_workbook(sys.argv[2])\nwb['Line_Types']['A4'] = 'CHANGED'\nwb.save(sys.argv[3])\n", encoding="utf-8")
    monkeypatch.setattr(config, "BUILDER_FILE", lossy)
    psi = tmp_path / "psi.xlsb"
    psi.write_bytes(b"x")
    res = bi.build_input(psi, prev, tmp_path / "o.xlsx", "punyadeep")
    assert res["ok"] is False and res["validation"]["ok"] is True and any("Line_Types differs" in f["message"] for f in res["carry_forward"])
    assert audit.read(event="build_done")[-1]["carry_errors"]


def test_build_reports_a_crashing_builder(tmp_path, builder):
    psi = tmp_path / "FAIL.xlsb"
    psi.write_bytes(b"x")
    with pytest.raises(bi.BuildRefused, match="builder failed:\nbuilder crashed: no PSI sheet"):
        bi.build_input(psi, planner_book(tmp_path, "prev.xlsx"), tmp_path / "o.xlsx", "punyadeep")
    assert "no PSI sheet" in audit.read(event="build_failed")[-1]["stderr"]


def test_build_wants_an_xlsb_psi(tmp_path, builder):
    psi = tmp_path / "psi.xlsx"
    psi.write_bytes(b"x")
    with pytest.raises(bi.BuildRefused, match=r"reads a .xlsb PSI"):
        bi.build_input(psi, planner_book(tmp_path, "prev.xlsx"), tmp_path / "o.xlsx", "punyadeep")


def test_the_cli_build_command_refuses_a_non_approver(tmp_path, builder, capsys):
    from moz_planner import cli
    psi = tmp_path / "psi.xlsb"
    psi.write_bytes(b"x")
    code = cli.main(["build", str(psi), str(shutil.copy(planner_book(tmp_path, "p.xlsx"), tmp_path / "p2.xlsx")), str(tmp_path / "o.xlsx"), "--user", "valter"])
    assert code == 2 and "may not approve an input build" in json.loads(capsys.readouterr().out)["refused"]


def test_sys_executable_is_what_the_builder_runs_with():
    assert config.PYTHON == sys.executable
