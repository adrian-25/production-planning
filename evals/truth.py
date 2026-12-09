"""Ground truth for the eval, taken from solver outputs and deterministic Python only (never typed in by hand, never produced by a model).

Reference answers come from the November reference workbooks. The what-if truth comes from running the same preview solver twice and diffing,
cached under evals/cache so it is computed once per solver version."""
import functools
import json
import pathlib
import shutil
import tempfile

from moz_planner import config, summary
from moz_planner.tools import apply_changes as ac
from moz_planner.tools import run_solver as rs

ROOT = config.ROOT
REF_CO = ROOT / "fixtures/reference/MOZ_RSA_WPP_Nov26_v22_OT_Constrained.xlsx"
REF_UN = ROOT / "fixtures/reference/MOZ_RSA_WPP_Nov26_v22_OT_Unconstrained.xlsx"
NOV_IN = ROOT / "fixtures/inputs/Nov26_input_reconstructed.xlsx"
CACHE = ROOT / "evals/cache"
COMPONENT, QTY = 10010186, 22881.02
SKU = 40046545


@functools.lru_cache
def reference() -> dict:
    s = summary.summarize_output(REF_CO)
    return {"fill": s["fill_pct"], "demand": s["demand_total"], "lost": s["shortfall_total"], "production": s["production_total"],
            "zero_dec": s["skus_at_zero_days"]["Dec-26"], "overtime": s["overtime_person_hours"], "by_cause": s["lost_by_cause"]}


def _sheet_value(sheet: str, filters: list, column: str):
    from moz_planner.tools import query_output as qo
    r = qo.query_output(REF_CO, sheet, filters, None, 5, None)
    return r["rows"][0][column]


@functools.lru_cache
def concern_p1() -> int:
    from moz_planner.tools import query_output as qo
    r = qo.query_output(REF_CO, "Concern_Center", [{"column": "Priority", "op": "eq", "value": "P1"}], None, 3, None)
    return int(r["rows"][0]["Count"])


@functools.lru_cache
def top_bottleneck() -> dict:
    from moz_planner.tools import query_output as qo
    r = qo.query_output(REF_CO, "Material_Bottlenecks", None, None, 14, None)
    best = max(r["rows"], key=lambda x: x["Released if Fixed Alone (solver test)"] or 0)
    return {"code": int(best["RM/PM Code"]), "released": float(best["Released if Fixed Alone (solver test)"])}


@functools.lru_cache
def golden_sku() -> dict:
    row = _row("Loss_Explainer", "SKU Code", SKU)
    return {"component": int(row["RM/PM Code"]), "driver": row["Driver"], "nov_lost": float(row["Lost Units"])}


def _row(sheet: str, col: str, value):
    from moz_planner.tools import query_output as qo
    return qo.query_output(REF_CO, sheet, [{"column": col, "op": "eq", "value": value}], None, 5, None)["rows"][0]


def short_units_from_driver(driver: str) -> float:
    """'short 8.7K G (have 709, need 9.4K)' -> 8700"""
    from .scoring import numbers_in
    return numbers_in(driver)[0]


def whatif_late_receipt() -> dict:
    """Run the preview solver on the November input and on the same input with the 22,881 November receipt moved to March. Cached."""
    f = CACHE / "whatif_late_receipt.json"
    _, sha = config.solver_pinned_ok()
    if f.exists():
        cached = json.loads(f.read_text(encoding="utf-8"))
        if cached.get("solver_sha256") == sha and cached.get("input_sha256") == config.sha256_file(NOV_IN):
            return cached
    saved = (config.RUNS_DIR, config.CHANGESETS_DIR, config.INPUTS_DIR, config.OUTPUTS_DIR, config.AUDIT_FILE)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="moz_truth_"))
    try:
        config.RUNS_DIR, config.CHANGESETS_DIR, config.INPUTS_DIR, config.OUTPUTS_DIR, config.AUDIT_FILE = (
            tmp, tmp / "cs", tmp / "inputs", tmp / "outputs", tmp / "audit.jsonl")
        change = [
            {"sheet": "Material_Master", "key": {"Component": COMPONENT}, "column": "Receipts_Nov", "old": QTY, "new": 0, "reason": "truth", "source": "user_stated"},
            {"sheet": "Material_Master", "key": {"Component": COMPONENT}, "column": "Receipts_Mar", "old": None, "new": QTY, "reason": "truth", "source": "user_stated"}]
        cs = ac.propose_changes(NOV_IN, change, "valter", "eval truth")
        changed = ac.apply_changes(cs["id"], "punyadeep")["output_path"]
        base = rs.run_solver(NOV_IN, "both", "base", "punyadeep", preview=True)["summaries"]
        after = rs.run_solver(changed, "both", "after", "punyadeep", preview=True)["summaries"]
        out = {"solver_sha256": sha, "input_sha256": config.sha256_file(NOV_IN)}
        for mode in ("constrained", "unconstrained"):
            out[mode] = {"fill_before": base[mode]["fill_pct"], "fill_after": after[mode]["fill_pct"],
                         "lost_before": base[mode]["shortfall_total"], "lost_after": after[mode]["shortfall_total"]}
        CACHE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out, indent=2), encoding="utf-8")
        return out
    finally:
        config.RUNS_DIR, config.CHANGESETS_DIR, config.INPUTS_DIR, config.OUTPUTS_DIR, config.AUDIT_FILE = saved
        shutil.rmtree(tmp, ignore_errors=True)


@functools.lru_cache
def demand_jan_old() -> float:
    from moz_planner.tools import query_input as qi
    r = qi.query_input(NOV_IN, "Demand_Forecast", [{"column": "SAP_Code", "op": "eq", "value": SKU}], None, 3)
    return float(r["rows"][0]["Jan 2027"])


@functools.lru_cache
def bml_manpower() -> float:
    from moz_planner.tools import query_input as qi
    r = qi.query_input(NOV_IN, "Plant_Manpower", [{"column": "Plant", "op": "eq", "value": "BML"}], None, 3)
    return float(r["rows"][0]["Total_Manpower"])
