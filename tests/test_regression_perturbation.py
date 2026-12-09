"""Regression and perturbation tests that actually run the solver.
preview tests: about 15 s each (default). slow tests: full workbooks, about 5 minutes (--runslow)."""
import openpyxl
import pytest

from conftest import NOV_IN, REF_CO, REF_UN
from moz_planner.tools import apply_changes as ac
from moz_planner.tools import compare_runs as cr
from moz_planner.tools import query_output as qo
from moz_planner.tools import run_solver as rs

COMP, NOV_RECEIPT = 10010186, 22881.02          # ACRA3 #33: tight in November (opening 9,315 + receipt 22,881 vs need 18,173)


def delay_receipt_changes():
    why = "supplier says the November receipt arrives in March instead (test)"
    return [
        {"sheet": "Material_Master", "key": {"Component": COMP}, "column": "Receipts_Nov", "old": NOV_RECEIPT, "new": 0, "reason": why, "source": "user_stated"},
        {"sheet": "Material_Master", "key": {"Component": COMP}, "column": "Receipts_Mar", "old": None, "new": NOV_RECEIPT, "reason": why, "source": "user_stated"},
    ]


def test_preview_reproduces_november_reference(sandbox):
    m = rs.run_solver(NOV_IN, "both", "reg_preview", "punyadeep", preview=True)
    un, co = m["summaries"]["unconstrained"], m["summaries"]["constrained"]
    assert round(un["fill_pct"], 2) == 96.63 and round(un["shortfall_total"]) == 1374132
    assert round(co["fill_pct"], 2) == 95.90 and round(co["shortfall_total"]) == 1667981
    assert round(un["demand_total"]) == 40722648
    assert {k: v for k, v in co["skus_at_zero_days"].items()} == {"Nov-26": 20, "Dec-26": 42, "Jan-27": 15, "Feb-27": 9, "Mar-27": 7}
    assert m["solver_sha256"]


def test_no_change_proposal_does_nothing(sandbox):
    cs = ac.propose_changes(NOV_IN, [], "valter", "no change")
    assert cs["status"] == "pending" and cs["diff"] == []


def test_delayed_receipt_hurts_constrained_not_unconstrained(sandbox):
    base = rs.run_solver(NOV_IN, "both", "base", "punyadeep", preview=True)
    cs = ac.propose_changes(NOV_IN, delay_receipt_changes(), "valter", "perturbation")
    assert cs["status"] == "pending", cs["errors"]
    new_in = ac.apply_changes(cs["id"], "punyadeep")["output_path"]
    alt = rs.run_solver(new_in, "both", "alt", "punyadeep", preview=True)
    # Unconstrained ignores RM/PM for production, so it must not move
    assert round(alt["summaries"]["unconstrained"]["shortfall_total"]) == round(base["summaries"]["unconstrained"]["shortfall_total"])
    # Constrained enforces RM/PM inside the lead time, so lost sales go up
    b, a = base["summaries"]["constrained"]["shortfall_total"], alt["summaries"]["constrained"]["shortfall_total"]
    assert a > b + 1000, (b, a)
    c = cr.compare_runs(base["summaries"]["constrained"], alt["summaries"]["constrained"], "base", "late receipt")
    assert c["fill_pct"]["delta_points"] < 0 and "preview" in c["note"]


@pytest.mark.slow
def test_full_run_matches_reference_workbooks_cell_for_cell(sandbox):
    m = rs.run_solver(NOV_IN, "both", "reg_full", "punyadeep")
    for mode, ref in (("unconstrained", REF_UN), ("constrained", REF_CO)):
        s = m["summaries"][mode]
        assert s["solver_printed"]["demand"] == 40722648 and s["solver_printed"]["skus"] == 404
        a = openpyxl.load_workbook(ref, data_only=True, read_only=True)
        b = openpyxl.load_workbook(m["outputs"][mode], data_only=True, read_only=True)
        assert a.sheetnames == b.sheetnames
        for n in a.sheetnames:
            if n == "Run_Metadata":
                continue                                      # run date and stage timings differ by design
            ra, rb = list(a[n].iter_rows(values_only=True)), list(b[n].iter_rows(values_only=True))
            assert len(ra) == len(rb), n
            for x, y in zip(ra, rb, strict=True):
                for u, v in zip(x, y, strict=False):
                    assert u == v or (isinstance(u, (int, float)) and isinstance(v, (int, float)) and abs(u - v) <= 1e-6 * max(1, abs(u))), (n, u, v)


@pytest.mark.slow
def test_full_constrained_run_names_the_delayed_component(sandbox):
    cs = ac.propose_changes(NOV_IN, delay_receipt_changes(), "valter", "perturbation")
    new_in = ac.apply_changes(cs["id"], "punyadeep")["output_path"]
    m = rs.run_solver(new_in, "constrained", "alt_full", "punyadeep")
    r = qo.query_output(m["outputs"]["constrained"], "Material_Bottlenecks", [{"column": "RM/PM Code", "op": "eq", "value": COMP}])
    assert r["matched"] == 1 and r["rows"][0]["Description"] == "ACRA3 #33"
