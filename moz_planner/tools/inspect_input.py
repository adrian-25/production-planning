"""inspect_input: what is in this input workbook, without loading anything into the model's context."""
import collections
from typing import Any

from .. import config, xl


def inspect_input(path) -> dict:
    wb = xl.load(path, True)
    out: dict[str, Any] = {"path": str(path), "sha256": config.sha256_file(path), "sheets": {}}
    for ws in wb.worksheets:
        out["sheets"][ws.title] = {"rows": max(ws.max_row - 3, 0), "cols": ws.max_column}
    missing = [s for s in config.INPUT_SHEETS if s not in wb.sheetnames]
    out["missing_sheets"] = missing
    if "Demand_Forecast" not in wb.sheetnames:
        return out

    months, stray = xl.horizon(wb["Demand_Forecast"])
    out["horizon"] = [f"{xl.month_abbr(m)} {y}" for y, m in months]
    out["stray_header_cells_after_horizon"] = [{"column": c, "value": str(v)} for c, v in stray]

    # counts
    sku = xl.table(wb["SKU_Master"])
    out["skus"] = {"total": len(sku),
                   "by_country": dict(collections.Counter(r["Country"] for _, r in sku)),
                   "by_category": dict(collections.Counter(r["Category"] for _, r in sku))}
    dem = xl.table(wb["Demand_Forecast"])
    ncol = len(months)
    first_cols = [k for k in (dem[0][1] if dem else {}).keys()][2:2 + ncol]
    per_month = {c: sum(r[c] for _, r in dem if xl.is_num(r.get(c))) for c in first_cols}
    sku_keys = {(r["SAP_Code"], r["Country"]) for _, r in sku}
    matched_total = sum(r[c] for _, r in dem if (r["SAP_Code"], r["Country"]) in sku_keys for c in first_cols if xl.is_num(r.get(c)))
    out["demand"] = {"rows": len(dem), "rows_matched_to_sku_master": sum(1 for _, r in dem if (r["SAP_Code"], r["Country"]) in sku_keys),
                     "total_by_month_all_rows": per_month, "total_horizon_all_rows": sum(per_month.values()),
                     "total_horizon_matched": matched_total,
                     "note": "The solver plans only rows that match SKU_Master; the matched total is the demand it reports."}
    out["bom_lines"] = max(wb["BOM"].max_row - 3, 0)
    out["components"] = max(wb["Material_Master"].max_row - 3, 0)
    mm = xl.table(wb["Material_Master"])
    out["material_flags"] = dict(collections.Counter(r.get("Source_Data_Flag") for _, r in mm))

    # Run_Control: every row not confirmed
    rc = xl.table(wb["Run_Control"])
    out["run_control"] = {"rows": len(rc),
                          "unconfirmed": [{"parameter": r["Parameter"], "value": r["Value"]} for _, r in rc if str(r.get("Confirmed")).strip().upper() == "N"]}
    origin = next((r["Value"] for _, r in rc if r["Parameter"] == "Input_Origin"), None)
    out["input_origin"] = origin
    out["synthetic"] = bool(origin and str(origin).upper().startswith("SYNTHETIC"))

    # Input_Checks by priority and type
    ic = xl.table(wb["Input_Checks"])
    out["input_checks"] = {"total": len(ic),
                           "by_priority": dict(sorted(collections.Counter(r.get("Priority") for _, r in ic).items(), key=lambda t: str(t[0]))),
                           "by_type_and_priority": {f"{t}|{p}": n for (t, p), n in sorted(collections.Counter((r.get("Check_Type"), r.get("Priority")) for _, r in ic).items(), key=str)}}
    pp = {r["Parameter"]: r["Value"] for _, r in xl.table(wb["Plan_Policy"])}
    out["plan_policy"] = {k: v for k, v in pp.items()}
    mp = {r["Parameter"]: r["Value"] for _, r in xl.table(wb["Material_Policy"])}
    out["material_policy"] = {k: str(v) for k, v in mp.items()}
    return out
