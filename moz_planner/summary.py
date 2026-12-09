"""Run summaries with ONE schema, from two sources:
  summarize_output(path)            -> parsed from the solver's output workbook (exact figures printed in its sheets)
  summarize_objects(D, res, mat)    -> computed from the solver's in-memory result (preview runs; no workbook written)
Schema keys: source, plan_mode, horizon, demand_total, production_total, shortfall_total, fill_pct, by_month{label:{demand,production,lost,...}},
overtime_person_hours, additional_mp_peak{plant}, skus_at_zero_days{label}, material{...}, checks{id:status}|None.
Every number says where it came from (see 'provenance').
"""
import openpyxl
from typing import Any

LOST_LABELS = {"Lost — RM/PM shortage": "lost_rm_pm", "Lost — no capacity": "lost_capacity", "Lost — data gap / not planned": "lost_data_other"}


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def summarize_output(path) -> dict:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    out: dict[str, Any] = {"source": "output_workbook", "path": str(path), "provenance": {}}
    # Executive_Summary key/value
    kv = {}
    for r in wb["Executive_Summary"].iter_rows(min_row=5, max_row=30, values_only=True):
        v = [x for x in r if x is not None]
        if len(v) >= 2 and isinstance(v[0], str):
            kv[v[0]] = v[1]
    out["plan_mode"] = "CONSTRAINED" if str(kv.get("Plan mode", "")).upper().startswith("CONSTRAINED") else "UNCONSTRAINED"
    out["horizon_text"] = kv.get("Horizon")
    # Dashboard units-by-month table
    rows = list(wb["Dashboard"].iter_rows(min_row=10, max_row=40, values_only=True))
    hdr_i = next(i for i, r in enumerate(rows) if r and "Units by month" in [x for x in r if x is not None][:1])
    hdr = [x for x in rows[hdr_i] if x is not None]
    labels = [h for h in hdr[1:] if h not in ("Horizon", "Opens")]
    out["horizon"] = labels
    by: dict[str, dict[str, Any]] = {l: {} for l in labels}
    tot: dict[str, Any] = {}
    for r in rows[hdr_i + 1: hdr_i + 8]:
        vals = [x for x in r if x is not None]
        if not vals or not isinstance(vals[0], str):
            continue
        name = vals[0]
        key = {"Demand": "demand", "Production": "production", **LOST_LABELS}.get(name)
        if name.startswith("Fill rate"):
            # the Dashboard's own monthly fill rate (one decimal, as shown on the sheet); nothing is calculated here
            for l, v in zip(labels, vals[1:1 + len(labels)], strict=False):
                by[l]["fill_pct"] = _num(v)
            continue
        if key:
            for l, v in zip(labels, vals[1:1 + len(labels)], strict=False):
                by[l][key] = _num(v)
            tot[key] = _num(vals[1 + len(labels)]) if len(vals) > 1 + len(labels) else None
    for l in labels:
        # the Dashboard shows each cause rounded to whole units, so the month total is the sum of the shown values (a planner adding the cells gets the same figure)
        by[l]["lost"] = float(sum(round(by[l].get(k) or 0.0) for k in LOST_LABELS.values()))
    out["by_month"] = by
    out["demand_total"] = tot.get("demand")
    out["production_total"] = tot.get("production")
    out["shortfall_total"] = _num(kv.get("Total shortfall"))
    out["fill_pct"] = None if not out["demand_total"] else 100.0 * (1 - (out["shortfall_total"] or 0) / out["demand_total"])
    out["lost_by_cause"] = {k: tot.get(k) for k in LOST_LABELS.values()}
    out["provenance"].update({"demand/production/lost": "Dashboard 'Units by month' table", "shortfall_total": "Executive_Summary 'Total shortfall'"})
    # Capacity_Plan: additional MP per plant
    add = {}
    for r in wb["Capacity_Plan"].iter_rows(min_row=6, values_only=True):
        v = [x for x in r if x is not None]
        if len(v) >= 4 and v[1] == "PLANT TOTAL" and v[2] == "Additional MP (plan)":
            add[v[0]] = max((_num(x) or 0.0) for x in v[3:3 + len(labels)])
    out["additional_mp_peak"] = add
    # Overtime_Plan
    ot = None
    for r in wb["Overtime_Plan"].iter_rows(min_row=6, values_only=True):
        v = [x for x in r if x is not None]
        if len(v) >= 3 and v[0] == "ALL PLANTS" and v[2] == "Overtime person-hours":
            ot = _num(v[-1])
            break
    out["overtime_person_hours"] = ot
    # Cover_Bands: SKUs at 0 days
    z = {}
    for r in wb["Cover_Bands"].iter_rows(min_row=6, values_only=True):
        v = [x for x in r if x is not None]
        if len(v) >= 3 and v[0] == "ALL SKUs" and str(v[1]).startswith("SKUs at 0 days"):
            z = {l: _num(x) for l, x in zip(labels, v[2:2 + len(labels)], strict=False)}
            break
    out["skus_at_zero_days"] = z
    # Run_Metadata: checks
    chk, on = {}, False
    for r in wb["Run_Metadata"].iter_rows(values_only=True):
        v = [x for x in r if x is not None]
        if v and v[0] == "Check ID":
            on = True
            continue
        if on and len(v) >= 3 and isinstance(v[0], str) and v[2] in ("PASS", "REVIEW", "FAIL", "NOT_TESTED_INPUT_MISSING"):
            chk[v[0]] = v[2]
    out["checks"] = chk
    out["material"] = {}
    return out


def summarize_objects(S, D, res, mat) -> dict:
    """S = the imported solver module (already read_input'ed), D = its input dict, res = result, mat = material rows."""
    HM = list(S.HORIZON_MONTHS)
    labels = list(S.MONTH_LABELS)
    sk = D["solved_skus"]
    by = {}
    for m, l in zip(HM, labels, strict=False):
        by[l] = {"demand": sum(D["demand"][k][HM.index(m)] for k in sk),
                 "production": sum(v for (k, p, mm), v in res["x"].items() if mm == m),
                 "lost": sum(v for (k, mm), v in res["short"].items() if mm == m),
                 "lost_rm_pm": None, "lost_capacity": None, "lost_data_other": None}
        # same one-decimal per cent figure the Dashboard's "Fill rate %" row shows for a full run
        by[l]["fill_pct"] = round(100.0 * (1 - by[l]["lost"] / by[l]["demand"]), 1) if by[l]["demand"] else None
    dem = sum(b["demand"] for b in by.values())
    prod = sum(b["production"] for b in by.values())
    short = sum(b["lost"] for b in by.values())
    ot_ph = None
    if res.get("ot_on"):
        wd = [D["working_days"][m] for m in HM]
        ot_ph = sum(v * wd[HM.index(m)] * res["ot_cfg"][p]["hn"] for (p, c, m), v in res["ot_e"].items() if p in res["ot_cfg"])
    add = {p: max(res["add"][(p, m)] for m in HM) for p in res["plants"]}
    zero = {}
    for mi, (m, l) in enumerate(zip(HM, labels, strict=False)):
        n = 0
        for k in sk:
            nd = D["demand"][k][mi + 1] if mi < len(HM) - 1 else (sum(D["demand"][k]) / len(HM))
            if nd > 0.5 and round(30.0 * res["inv"][(k, m)] / nd, 1) <= 0.05:      # same rule as the solver's Cover_Bands 'SKUs at 0 days'
                n += 1
        zero[l] = n
    neg_in = sum(1 for r in mat if r["frozen_n"] and any(x["balance"] < -S.neg_tol(r) for x in r["monthly"][:r["frozen_n"]]))
    neg_any = sum(1 for r in mat if any(x["balance"] < -S.neg_tol(r) for x in r["monthly"]))
    return {"source": "preview", "plan_mode": "CONSTRAINED" if res.get("constrained") else "UNCONSTRAINED", "horizon": labels,
            "by_month": by, "demand_total": dem, "production_total": prod, "shortfall_total": short,
            "fill_pct": 100.0 * (1 - short / dem) if dem else None, "lost_by_cause": None,
            "overtime_person_hours": ot_ph, "additional_mp_peak": add, "skus_at_zero_days": zero, "checks": None,
            "material": {"components": len(mat), "negative_anywhere": neg_any, "negative_inside_lead_time": neg_in, "enforced_components": len(res.get("enforced", {}))},
            "provenance": {"all": "computed from the solver's in-memory result; no workbook written; cause buckets need the full run"}}
