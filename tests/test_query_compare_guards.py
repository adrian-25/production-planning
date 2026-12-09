import shutil

import openpyxl
import pytest

from conftest import DEC_HYBRID, DEC_SYN, NOV_IN, REF_CO, REF_UN
from moz_planner import audit, config, summary
from moz_planner.tools import build_input as bi
from moz_planner.tools import compare_runs as cr
from moz_planner.tools import query_output as qo
from moz_planner.tools import run_solver as rs


# ---------- query_output ----------
def test_query_material_bottlenecks_names_the_golden_component_and_carries_banner():
    r = qo.query_output(REF_CO, "Material_Bottlenecks", [{"column": "RM/PM Code", "op": "eq", "value": 10010670}])
    assert r["matched"] == 1 and r["banner"] == config.MATERIAL_BANNER
    assert r["rows"][0]["Description"] == "PP BOBBIN T-TYPE #39"


def test_query_loss_explainer_filter_by_sku_and_limit():
    r = qo.query_output(REF_CO, "Loss_Explainer", [{"column": "SKU Code", "op": "eq", "value": 40046545}], limit=3)
    assert r["matched"] >= 1 and r["returned"] <= 3
    assert all(str(int(x["SKU Code"])) == "40046545" for x in r["rows"])


def test_query_cap_and_columns():
    r = qo.query_output(REF_UN, "FG_Production_Plan", columns=["SKU Code", "Metric"], limit=100000)
    assert r["returned"] <= qo.MAX_ROWS and set(r["rows"][0]) == {"row", "SKU Code", "Metric"}


def test_query_refuses_input_copies_and_unknown_things():
    with pytest.raises(qo.QueryError):
        qo.query_output(REF_UN, "IN_BOM")
    with pytest.raises(qo.QueryError):
        qo.query_output(REF_UN, "Nope")
    with pytest.raises(qo.QueryError):
        qo.query_output(REF_UN, "Loss_Explainer", [{"column": "Nope", "op": "eq", "value": 1}])


def test_query_raw_sheet_dashboard_kpis():
    r = qo.query_output(REF_UN, "Dashboard", row_range=(7, 9))
    cells = [list(x["cells"].values()) for x in r["rows"]]
    assert "96.6%" in cells[1]


# ---------- summaries ----------
@pytest.mark.parametrize("path,fill,short,zero", [
    (REF_UN, 96.6256, 1374132, {"Nov-26": 4, "Dec-26": 23, "Jan-27": 1, "Feb-27": 2, "Mar-27": 6}),
    (REF_CO, 95.9040, 1667981, {"Nov-26": 20, "Dec-26": 42, "Jan-27": 15, "Feb-27": 9, "Mar-27": 7}),
])
def test_summary_matches_reference(path, fill, short, zero):
    s = summary.summarize_output(path)
    assert round(s["fill_pct"], 4) == fill and round(s["shortfall_total"]) == short
    assert round(s["demand_total"]) == 40722648
    assert {k: int(v) for k, v in s["skus_at_zero_days"].items()} == zero


@pytest.mark.parametrize("path, fills", [
    (REF_CO, {"Nov-26": 91.2, "Dec-26": 94.3, "Jan-27": 99.5, "Feb-27": 99.7, "Mar-27": 99.6}),
    (REF_UN, {"Nov-26": 92.7, "Dec-26": 95.0, "Jan-27": 100.0, "Feb-27": 100.0, "Mar-27": 100.0}),
])
def test_summary_month_fill_is_the_dashboard_row(path, fills):
    """The monthly fill rate is the Dashboard's own 'Fill rate %' row, read, not calculated."""
    s = summary.summarize_output(path)
    assert {m: v["fill_pct"] for m, v in s["by_month"].items()} == fills


def test_compare_carries_month_fill_before_and_after():
    c = cr.compare_runs(REF_CO, REF_CO)
    assert c["by_month"]["Nov-26"]["fill_pct"] == {"before": 91.2, "after": 91.2, "delta": 0.0}


def test_summary_lost_by_cause_constrained():
    s = summary.summarize_output(REF_CO)
    assert s["lost_by_cause"]["lost_rm_pm"] == 279055 and s["lost_by_cause"]["lost_data_other"] == 1374132 and s["lost_by_cause"]["lost_capacity"] == 14793


# ---------- compare_runs ----------
def test_compare_same_run_has_zero_deltas():
    c = cr.compare_runs(REF_CO, REF_CO)
    assert c["fill_pct"]["delta_points"] == 0 and c["shortfall_total"]["delta"] == 0
    assert c["sku_lost_units_top_changes"] == [] and c["material_bottlenecks"]["new"] == {} and c["material_bottlenecks"]["cleared"] == {}


def test_compare_refuses_mixed_plan_modes():
    assert "error" in cr.compare_runs(REF_UN, REF_CO)


def test_compare_marks_preview_sources():
    a = summary.summarize_output(REF_CO)
    b = dict(a, source="preview", lost_by_cause=None)
    c = cr.compare_runs(a, b)
    assert "preview" in c["note"] and c["lost_by_cause"]["lost_rm_pm"]["delta"] is None


# ---------- run_solver guards (no solver run) ----------
def test_run_refused_for_non_approver(sandbox):
    with pytest.raises(rs.RunRefused, match="may not approve"):
        rs.run_solver(NOV_IN, "both", "x", "valter")
    assert audit.read(event="refuse")


def test_run_refused_when_input_invalid(sandbox):
    with pytest.raises(rs.RunRefused, match="validation errors"):
        rs.run_solver(DEC_HYBRID, "both", "x", "punyadeep", preview=True)


def test_run_refused_for_bad_name_and_mode(sandbox):
    with pytest.raises(rs.RunRefused):
        rs.run_solver(NOV_IN, "both", "../evil", "punyadeep")
    with pytest.raises(rs.RunRefused):
        rs.run_solver(NOV_IN, "everything", "x", "punyadeep")


def test_run_refused_when_solver_file_is_modified(sandbox, monkeypatch, tmp_path):
    fake = tmp_path / "solver"
    fake.mkdir()
    shutil.copy(config.SOLVER_FILE, fake / "moz_rsa_solver_lines.py")
    (fake / "moz_rsa_solver_lines.py").write_text((fake / "moz_rsa_solver_lines.py").read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    shutil.copy(config.SOLVER_DIR / "SHA256SUMS", fake / "SHA256SUMS")
    monkeypatch.setattr(config, "SOLVER_DIR", fake)
    monkeypatch.setattr(config, "SOLVER_FILE", fake / "moz_rsa_solver_lines.py")
    with pytest.raises(rs.RunRefused, match="SHA256SUMS"):
        rs.run_solver(NOV_IN, "both", "x", "punyadeep", preview=True)


def test_vendored_solver_matches_recorded_hash():
    ok, got = config.solver_pinned_ok()
    assert ok, got


# ---------- build_input ----------
def test_build_refuses_without_psi(sandbox, tmp_path):
    with pytest.raises(bi.BuildRefused, match="No PSI"):
        bi.build_input(None, DEC_SYN, tmp_path / "o.xlsx", "punyadeep")
    with pytest.raises(bi.BuildRefused, match="No PSI"):
        bi.build_input(tmp_path / "missing.xlsb", DEC_SYN, tmp_path / "o.xlsx", "punyadeep")
    with pytest.raises(bi.BuildRefused, match="may not approve"):
        bi.build_input(None, DEC_SYN, tmp_path / "o.xlsx", "valter")


def test_carry_forward_identical_is_clean():
    assert bi.verify_carry_forward(DEC_SYN, DEC_SYN) == []


def test_carry_forward_detects_dropped_not_constrain_markers_and_cover_bands(tmp_path):
    p = tmp_path / "new.xlsx"
    shutil.copy(DEC_SYN, p)
    wb = openpyxl.load_workbook(p)
    ws = wb["BOM"]
    col = next(c for c in range(1, ws.max_column + 1) if "constrain" in str(ws.cell(3, c).value).lower())
    ws.delete_cols(col)                                             # what the builder would do (it writes 7 columns)
    pp = wb["Plan_Policy"]
    for r in range(4, pp.max_row + 1):
        if str(pp.cell(r, 1).value).startswith("Cover_Band_3"):
            pp.cell(r, 2).value = None
    wb.save(p)
    msgs = [f["message"] for f in bi.verify_carry_forward(DEC_SYN, p) if f["severity"] == "ERROR"]
    assert any("To_Not_Constrain" in m for m in msgs)
    assert any("Cover_Band_3_Days" in m for m in msgs)
