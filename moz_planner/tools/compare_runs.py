"""compare_runs: deterministic before/after diff of two runs of the SAME plan mode. No LLM arithmetic.
Accepts summary dicts (from run_solver / summarize_output) or paths to output workbooks. When both are full workbooks it also diffs
the per-SKU lost sales (Loss_Explainer) and the material bottlenecks (Material_Bottlenecks).
"""
import collections
import logging

import openpyxl

from .. import summary as _summary

log = logging.getLogger(__name__)


def _as_summary(x):
    if isinstance(x, dict):
        return x
    return _summary.summarize_output(x)


def _d(a, b, nd=0):
    """Change from a to b, taken between the values as they are shown (rounded to nd decimals), so a planner who subtracts the two displayed numbers gets the displayed change."""
    if a is None or b is None:
        return None
    return round(round(b, nd) - round(a, nd), nd)


def _sku_loss(path):
    out = collections.defaultdict(float)
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        if "Loss_Explainer" not in wb.sheetnames:
            return out
        rows = wb["Loss_Explainer"].iter_rows(min_row=5, values_only=True)
        hdr = [str(c).strip() if c is not None else None for c in next(rows)]
        i_s, i_l = hdr.index("SKU Code"), hdr.index("Lost Units")
        i_c = hdr.index("Country")
        for r in rows:
            if r[i_s] is not None and isinstance(r[i_l], (int, float)):
                out[(r[i_c], str(int(r[i_s])) if isinstance(r[i_s], (int, float)) else str(r[i_s]))] += r[i_l]
    except (OSError, KeyError, ValueError, StopIteration) as e:      # a sheet that cannot be read is reported, not hidden
        log.warning("compare_runs: could not read %s: %r", path, e)
    return out


def _bottlenecks(path):
    out = {}
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        if "Material_Bottlenecks" not in wb.sheetnames:
            return out
        rows = wb["Material_Bottlenecks"].iter_rows(min_row=5, values_only=True)
        hdr = [str(c).strip() if c is not None else None for c in next(rows)]
        i_c, i_d = hdr.index("RM/PM Code"), hdr.index("Description")
        i_r = next(i for i, h in enumerate(hdr) if h and h.startswith("Released if Fixed Alone"))
        for r in rows:
            if r[i_c] is not None:
                out[str(int(r[i_c])) if isinstance(r[i_c], (int, float)) else str(r[i_c])] = {"description": r[i_d], "released_if_fixed_alone": r[i_r]}
    except (OSError, KeyError, ValueError, StopIteration) as e:      # a sheet that cannot be read is reported, not hidden
        log.warning("compare_runs: could not read %s: %r", path, e)
    return out


def top_bottlenecks(path, n: int = 5) -> list[dict]:
    """The n raw or packing materials that limit a full run the most, from the solver's own Material_Bottlenecks sheet, largest 'Released if Fixed Alone' first."""
    rows = [{"code": k, **v} for k, v in _bottlenecks(path).items()]
    rows.sort(key=lambda r: -(r["released_if_fixed_alone"] if isinstance(r["released_if_fixed_alone"], (int, float)) else 0))
    return rows[:n]


def compare_runs(before, after, label_before="before", label_after="after") -> dict:
    a, b = _as_summary(before), _as_summary(after)
    if a["plan_mode"] != b["plan_mode"]:
        return {"error": f"plan modes differ ({a['plan_mode']} vs {b['plan_mode']}); compare Constrained with Constrained"}
    res = {"plan_mode": a["plan_mode"], "labels": [label_before, label_after], "sources": [a["source"], b["source"]]}
    res["fill_pct"] = {label_before: a["fill_pct"], label_after: b["fill_pct"], "delta_points": _d(a["fill_pct"], b["fill_pct"], 2)}
    for k in ("demand_total", "production_total", "shortfall_total", "overtime_person_hours"):
        res[k] = {label_before: a.get(k), label_after: b.get(k), "delta": _d(a.get(k), b.get(k))}
    cause = {}
    for k in ("lost_rm_pm", "lost_capacity", "lost_data_other"):
        va = (a.get("lost_by_cause") or {}).get(k)
        vb = (b.get("lost_by_cause") or {}).get(k)
        cause[k] = {label_before: va, label_after: vb, "delta": _d(va, vb)}
    res["lost_by_cause"] = cause
    if a["source"] == "preview" or b["source"] == "preview":
        res["note"] = "At least one side is a preview run: cause buckets are not available. Confirm with a full run before quoting causes."
    plants = sorted(set(a["additional_mp_peak"]) | set(b["additional_mp_peak"]))
    res["additional_mp_peak"] = {p: {label_before: a["additional_mp_peak"].get(p), label_after: b["additional_mp_peak"].get(p),
                                     "delta": _d(a["additional_mp_peak"].get(p), b["additional_mp_peak"].get(p))} for p in plants}
    common = [m for m in a["horizon"] if m in b["horizon"]]
    res["months_compared"] = common
    res["by_month"] = {m: {"lost": {label_before: a["by_month"][m]["lost"], label_after: b["by_month"][m]["lost"], "delta": _d(a["by_month"][m]["lost"], b["by_month"][m]["lost"])},
                           "production": {label_before: a["by_month"][m]["production"], label_after: b["by_month"][m]["production"], "delta": _d(a["by_month"][m]["production"], b["by_month"][m]["production"])},
                           "fill_pct": {label_before: a["by_month"][m].get("fill_pct"), label_after: b["by_month"][m].get("fill_pct"),
                                        "delta": _d(a["by_month"][m].get("fill_pct"), b["by_month"][m].get("fill_pct"))}}
                       for m in common}
    res["skus_at_zero_days"] = {m: {label_before: (a.get("skus_at_zero_days") or {}).get(m), label_after: (b.get("skus_at_zero_days") or {}).get(m)} for m in common}
    if a.get("checks") and b.get("checks"):
        res["checks_changed"] = {k: [a["checks"].get(k), b["checks"].get(k)] for k in sorted(set(a["checks"]) | set(b["checks"])) if a["checks"].get(k) != b["checks"].get(k)}
    if a["source"] == "output_workbook" and b["source"] == "output_workbook":
        la, lb = _sku_loss(a["path"]), _sku_loss(b["path"])
        deltas = sorted(((k, lb.get(k, 0.0) - la.get(k, 0.0), la.get(k, 0.0), lb.get(k, 0.0)) for k in set(la) | set(lb)), key=lambda t: -abs(t[1]))
        res["sku_lost_units_top_changes"] = [{"country": k[0], "sku": k[1], label_before: x, label_after: y, "delta": d} for k, d, x, y in deltas[:15] if abs(d) > 0.5]
        ba, bb = _bottlenecks(a["path"]), _bottlenecks(b["path"])
        res["material_bottlenecks"] = {"new": {k: v for k, v in bb.items() if k not in ba}, "cleared": {k: v for k, v in ba.items() if k not in bb},
                                       "still_limiting": {k: {label_before: ba[k]["released_if_fixed_alone"], label_after: bb[k]["released_if_fixed_alone"], "description": bb[k]["description"]} for k in bb if k in ba}}
    fa, fb = a["fill_pct"], b["fill_pct"]
    res["headline"] = (f"Fill {fa:.2f} % -> {fb:.2f} % ({res['fill_pct']['delta_points']:+.2f} points); shortfall {a['shortfall_total']:,.0f} -> {b['shortfall_total']:,.0f} units "
                       f"({b['shortfall_total'] - a['shortfall_total']:+,.0f}).")
    return res
