"""validate_input: sanity checks before any run. Returns findings, never guesses or fixes anything.

Severity: ERROR = the solver will crash or silently plan the wrong thing; WARN = review before trusting; INFO = disclosed fact.
Each finding: {id, severity, sheet, message, where, count}.
"""
import collections
import itertools
import re
from typing import Any

from .. import xl

PLANT_FLAG_OK = {"YES", "NO", "N", ""}


def _f(id_, sev, sheet, msg, where=None, count=None):
    return {"id": id_, "severity": sev, "sheet": sheet, "message": msg, "where": where or [], "count": count if count is not None else len(where or [])}


def validate_input(path) -> dict:
    from .. import config
    wbv = xl.load(path, True)          # cached values: what the solver reads
    wbf = xl.load(path, False)         # formulas
    F = []

    # V01 sheets
    missing = [s for s in config.INPUT_SHEETS if s not in wbv.sheetnames]
    if missing:
        F.append(_f("V01", "ERROR", "-", f"Missing input sheets: {missing}"))
        return _result(path, F, [])
    # V02 horizon
    months, stray = xl.horizon(wbv["Demand_Forecast"])
    if not months:
        F.append(_f("V02", "ERROR", "Demand_Forecast", "No month headers like 'Dec 2026' from column C in row 3."))
        return _result(path, F, [])
    for (y0, m0), (y1, m1) in itertools.pairwise(months):
        if y1 * 12 + m1 != y0 * 12 + m0 + 1:
            F.append(_f("V02", "ERROR", "Demand_Forecast", "Month headers are not consecutive months."))
            break
    HM = [xl.month_abbr(m) for _, m in months]
    for c, v in stray:
        col = wbv["Demand_Forecast"].cell(3, c).column_letter
        nf = sum(1 for r in range(4, wbf["Demand_Forecast"].max_row + 1)
                 if isinstance(wbf["Demand_Forecast"].cell(r, c).value, str) and str(wbf["Demand_Forecast"].cell(r, c).value).startswith("="))
        F.append(_f("V02", "WARN", "Demand_Forecast", f"Header '{v}' in column {col} is after the last month column and is ignored by the solver"
                    + (f" ({nf} formula cells)" if nf else "") + ". Remove it if it is not intended.", [f"{col}3"]))

    # V03 month-specific columns exist for every horizon month
    need = {"Material_Master": [f"Receipts_{m}" for m in HM], "Plant_PPP": [f"PPP_{m}" for m in HM], "MP_Capacity": [f"Working_Days_{m}" for m in HM]}
    for sheet, cols in need.items():
        hm = xl.header_map(wbv[sheet])
        gone = [c for c in cols if c not in hm]
        if gone:
            F.append(_f("V03", "ERROR", sheet, f"No column for horizon month(s): {gone}. The solver will not start."))
    hm_ot = xl.header_map(wbv["Overtime"])
    gone = [f"OT_Max_{m}" for m in HM if f"OT_Max_{m}" not in hm_ot]
    if gone:
        F.append(_f("V03", "WARN", "Overtime", f"No {gone}: the solver falls back to Max_OT_Hours_per_Day for those months."))
    hm_mm = xl.header_map(wbv["Material_Master"])
    if not any(h.startswith("Opening_Stock") for h in hm_mm):
        F.append(_f("V03", "ERROR", "Material_Master", "No 'Opening_Stock...' column."))
    for sheet, prefix in (("Material_Master", "Opening_Stock_"), ("Opening_Inventory_FG", "Opening_Qty_")):
        for h in xl.header_map(wbv[sheet]):
            if h.startswith(prefix):
                lab = h[len(prefix):][:3]
                if lab != HM[0]:
                    F.append(_f("V16", "WARN", sheet, f"Header '{h}' names {lab} but the horizon starts in {HM[0]}. Check which month these values belong to "
                                "(opening stock should be the position at the START of the first horizon month)."))

    # V04 code types: SAP codes / component codes must be numbers, not text
    sku = xl.table(wbv["SKU_Master"])
    sku_codes = {r["SAP_Code"] for _, r in sku}
    bad = [f"SKU_Master!A{rn}" for rn, r in sku if not xl.int_like(r["SAP_Code"])]
    if bad:
        F.append(_f("V04", "ERROR", "SKU_Master", "SAP_Code is not a number (text or other) in some rows.", bad[:10], len(bad)))
    def textnum(v):      # "40046556" stored as text = the bug; other text (FMCG codes) is a legitimate unmatched row
        return isinstance(v, str) and v.strip().isdigit()

    ws = wbv["BOM"]
    bom_fg_types: collections.Counter[str] = collections.Counter()
    bom_comp_types: collections.Counter[str] = collections.Counter()
    bom_fg_codes = set()
    for r in range(4, ws.max_row + 1):
        fg = ws.cell(r, 1).value
        if fg is None:
            continue
        bom_fg_types[type(fg).__name__] += 1
        bom_comp_types[type(ws.cell(r, 3).value).__name__] += 1
        bom_fg_codes.add(fg)
    if set(bom_fg_types) - {"int", "float"}:
        n_match = sum(1 for c in sku_codes if c in bom_fg_codes)
        F.append(_f("V04", "ERROR", "BOM", f"FG_Material is stored as {dict(bom_fg_types)} (must be numbers). The solver matches BOM by number, so only {n_match} of {len(sku_codes)} SKU codes "
                    "would get a BOM: material feasibility would silently be empty. Convert the column to numbers.", [], sum(bom_fg_types.values())))
    elif set(bom_comp_types) - {"int", "float"}:
        F.append(_f("V04", "ERROR", "BOM", f"Component is stored as {dict(bom_comp_types)} (must be numbers)."))
    else:
        n_with = sum(1 for c in sku_codes if c in bom_fg_codes)
        if n_with < len(sku_codes):
            F.append(_f("V04", "INFO", "BOM", f"{len(sku_codes) - n_with} of {len(sku_codes)} SKU codes have no BOM lines (disclosed in Input_Checks / Concern_Center)."))
    mm = xl.table(wbv["Material_Master"])
    mm_codes = {r["Component"] for _, r in mm}
    comp_codes = {wbv["BOM"].cell(r, 3).value for r in range(4, wbv["BOM"].max_row + 1) if wbv["BOM"].cell(r, 1).value is not None}
    if comp_codes and not (mm_codes & comp_codes) and mm_codes:
        F.append(_f("V04", "ERROR", "Material_Master", "No BOM component code matches a Material_Master code (type mismatch?)."))
    nomaster = comp_codes - mm_codes
    if nomaster:
        F.append(_f("V04", "WARN", "BOM", f"{len(nomaster)} BOM component(s) have no Material_Master row; their SKUs are not planned.", sorted(map(str, nomaster))[:10], len(nomaster)))
    for sheet in ("Demand_Forecast", "Opening_Inventory_FG"):
        rows_ = xl.table(wbv[sheet])
        bad = [f"{sheet}!A{rn}" for rn, r in rows_ if textnum(r["SAP_Code"])]
        if bad:
            F.append(_f("V04", "ERROR", sheet, "SAP_Code is a number stored as text in some rows (it will not match SKU_Master).", bad[:10], len(bad)))
        other = [f"{sheet}!A{rn}={r['SAP_Code']!r}" for rn, r in rows_ if not xl.int_like(r["SAP_Code"]) and not textnum(r["SAP_Code"])]
        if other:
            F.append(_f("V04", "INFO", sheet, "Non-numeric item codes (other Godrej lines on the forecast sheet); they have no SKU_Master row and stay excluded.", other[:5], len(other)))

    # V05 numeric columns must hold numbers (a stray character crashes the solver or is silently read as 0)
    num_cols = {
        "Demand_Forecast": [f for f in list(xl.header_map(wbv["Demand_Forecast"]))[2:2 + len(HM)]],
        "Opening_Inventory_FG": [h for h in xl.header_map(wbv["Opening_Inventory_FG"]) if h.startswith("Opening_Qty_")],
        "Material_Master": ["Conversion_Factor", "Lead_Time_Days"] + [h for h in hm_mm if h.startswith("Opening_Stock")] + [f"Receipts_{m}" for m in HM],
        "Plant_PPP": [f"PPP_{m}" for m in HM],
        "MP_Capacity": [f"Working_Days_{m}" for m in HM],
        "Plant_Manpower": ["Total_Manpower"],
        "SKU_Master": ["PPP_Legacy_Superseded"],
    }
    for sheet, cols in num_cols.items():
        ws = wbv[sheet]
        hm = xl.header_map(ws)
        bad = []
        for col in cols:
            if col not in hm:
                continue
            for r in range(4, ws.max_row + 1):
                if ws.cell(r, 1).value is None:
                    continue
                v = ws.cell(r, hm[col]).value
                if v is not None and not xl.is_num(v):
                    bad.append(f"{sheet}!{ws.cell(r, hm[col]).coordinate}={v!r}")
        if bad:
            sev = "ERROR" if sheet != "Material_Master" or True else "WARN"
            F.append(_f("V05", sev, sheet, f"{len(bad)} cell(s) in numeric columns hold text. The solver can crash or read them wrongly.", bad[:10], len(bad)))
    neg = []
    for sheet, cols in (("Demand_Forecast", num_cols["Demand_Forecast"]), ("Opening_Inventory_FG", num_cols["Opening_Inventory_FG"])):
        ws = wbv[sheet]; hm = xl.header_map(ws)
        for col in cols:
            for r in range(4, ws.max_row + 1):
                v = ws.cell(r, hm[col]).value if col in hm else None
                if v is not None and xl.is_num(v) and v < 0:
                    neg.append(f"{sheet}!{ws.cell(r, hm[col]).coordinate}={v}")
    if neg:
        F.append(_f("V10", "ERROR", "Demand/Opening", "Negative demand or opening quantity.", neg[:10], len(neg)))

    # V06 formulas in the workbook: cached values are what the solver reads; a save by a script drops them
    form: collections.Counter[str] = collections.Counter()
    for ws in wbf.worksheets:
        if ws.title not in config.INPUT_SHEETS:
            continue
        for row in ws.iter_rows(min_row=4):
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    form[ws.title] += 1
    for sheet, n in form.items():
        F.append(_f("V06", "WARN", sheet, f"{n} formula cell(s). The solver reads cached values; a script that saves the workbook drops them. apply_changes refuses to edit a workbook with formulas in solver-read columns.", [], n))

    # V07 Plan_Policy / cover bands
    pp = {r["Parameter"]: r["Value"] for _, r in xl.table(wbv["Plan_Policy"])}
    ss: Any = pp.get("Safety_Stock_Days")
    if not xl.is_num(ss) or ss <= 0:
        F.append(_f("V07", "ERROR", "Plan_Policy", f"Safety_Stock_Days = {ss!r}: must be a positive number."))
        ss = None
    bands = {k: v for k, v in pp.items() if re.match(r"^Cover_Band_\d+_Days$", str(k))}
    used = {k: v for k, v in bands.items() if v not in (None, "")}
    if not bands:
        F.append(_f("V07", "WARN", "Plan_Policy", "No Cover_Band_<n>_Days rows: the solver behaves as v1.6 (single safety floor). Expected 8 rows (2,4,6,8,10,15,20,25) in the current release; the builder was not re-run since v1.3, so check carry-forward."))
    else:
        for k, v in used.items():
            if not xl.is_num(v):
                F.append(_f("V07", "ERROR", "Plan_Policy", f"{k} = {v!r} is not a number (the solver ignores it)."))
            elif v <= 0 or (ss is not None and v >= ss):
                F.append(_f("V07", "ERROR", "Plan_Policy", f"{k} = {v:g} must be > 0 and < Safety_Stock_Days ({ss:g}); the solver would ignore it."))
        vals = [v for v in used.values() if xl.is_num(v)]
        if len(vals) != len(set(vals)):
            F.append(_f("V07", "WARN", "Plan_Policy", "Two cover bands have the same value; duplicates are merged."))

    # V08 Plan_Start_Date
    mp = {r["Parameter"]: r["Value"] for _, r in xl.table(wbv["Material_Policy"])}
    psd = mp.get("Plan_Start_Date")
    import datetime
    if isinstance(psd, datetime.datetime):
        if (psd.year, psd.month) != months[0]:
            F.append(_f("V08", "WARN", "Material_Policy", f"Plan_Start_Date {psd:%Y-%m-%d} is not in the first horizon month ({HM[0]} {months[0][0]}). Day 0 of every lead time moves with it."))
    elif psd is not None:
        F.append(_f("V08", "WARN", "Material_Policy", f"Plan_Start_Date = {psd!r} is not a date."))

    # V09 data gaps (disclosed, expected)
    gaps = [r["Component"] for _, r in mm if r.get("Source_Data_Flag") == "FAIL"]
    if gaps:
        F.append(_f("V09", "INFO", "Material_Master", f"{len(gaps)} component(s) flagged FAIL (no stock figure and/or conversion factor); SKUs using them are not planned.", [str(g) for g in gaps[:10]], len(gaps)))
    pm = xl.table(wbv["Plant_Manpower"])
    plants = [r["Plant"] for _, r in pm]
    for _, r in pm:
        if not xl.is_num(r.get("Total_Manpower")):
            F.append(_f("V09", "ERROR", "Plant_Manpower", f"Total_Manpower missing for {r['Plant']}."))
    # V11 plant flags
    hm_s = {h.upper(): h for h in xl.header_map(wbv["SKU_Master"])}
    flag_cols = [p for p in plants if p.upper() in hm_s]
    if flag_cols and len(flag_cols) < len(plants):
        F.append(_f("V11", "ERROR", "SKU_Master", f"Plant flag column(s) exist for {flag_cols} but not for {[p for p in plants if p not in flag_cols]}. The solver stops."))
    if not flag_cols:
        F.append(_f("V11", "WARN", "SKU_Master", "No plant flag columns: eligibility falls back to market + PPP row (ELIG01 NOT_TESTED)."))
    odd = []
    for _rn, r in sku:
        for p in flag_cols:
            v = r.get(hm_s[p.upper()])
            if str(v if v is not None else "").strip().upper() not in PLANT_FLAG_OK:
                odd.append(f"SKU_Master {r['SAP_Code']}/{p}={v!r}")
    if odd:
        F.append(_f("V11", "WARN", "SKU_Master", "Plant flags other than YES/NO/blank are treated as not eligible.", odd[:10], len(odd)))

    # V13 duplicates
    for sheet, keys in (("SKU_Master", ("SAP_Code", "Country")), ("Demand_Forecast", ("SAP_Code", "Country")), ("Opening_Inventory_FG", ("SAP_Code", "Country")),
                        ("Material_Master", ("Component",)), ("Plant_PPP", ("Plant", "Category", "Product_Name"))):
        cnt = collections.Counter(tuple(str(r.get(k)).strip().upper() for k in keys) for _, r in xl.table(wbv[sheet]))
        d = [k for k, n in cnt.items() if n > 1]
        if d:
            F.append(_f("V13", "WARN", sheet, f"{len(d)} duplicate key(s); the solver keeps the last row.", [str(k) for k in d[:10]], len(d)))
    # V14 synthetic
    rc = {r["Parameter"]: r["Value"] for _, r in xl.table(wbv["Run_Control"])}
    if str(rc.get("Input_Origin", "")).upper().startswith("SYNTHETIC"):
        F.append(_f("V14", "WARN", "Run_Control", "Input_Origin = " + str(rc["Input_Origin"]) + ": synthetic data, not a PSI build. Not for a real planning decision."))
    # V15 PPP rows with a non-positive month are ignored by the solver
    ws = wbv["Plant_PPP"]; hm = xl.header_map(ws)
    bad = []
    for r in range(4, ws.max_row + 1):
        if ws.cell(r, 1).value is None:
            continue
        vals = [ws.cell(r, hm[f"PPP_{m}"]).value for m in HM if f"PPP_{m}" in hm]
        if not all(xl.is_num(v) and v > 0 for v in vals):
            bad.append(f"{ws.cell(r,1).value}/{ws.cell(r,2).value}/{ws.cell(r,3).value}")
    if bad:
        F.append(_f("V15", "WARN", "Plant_PPP", "PPP row(s) with a blank or non-positive month are ignored by the solver (those products cannot be produced at that plant).", bad[:10], len(bad)))
    return _result(path, F, HM)


def _result(path, findings, HM):
    c = collections.Counter(f["severity"] for f in findings)
    return {"path": str(path), "horizon": HM, "ok": c["ERROR"] == 0,
            "counts": {"ERROR": c["ERROR"], "WARN": c["WARN"], "INFO": c["INFO"]}, "findings": findings}
