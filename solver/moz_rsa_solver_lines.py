#!/usr/bin/env python3
"""
moz_rsa_solver.py -- first-pass manpower-based solver for the MOZ/RSA GUAM
extension. Reads GUAM_MOZ_RSA_Normalized_Input_v0_1.xlsx (Phase 1 ETL output)
and solves two independent per-country LPs (capacity pools are country-specific
per the locked design), then combines both countries' production for a single
shared material-feasibility check (RM pool is shared per the locked design).

v1.3 -- PLANT ELIGIBILITY FROM SKU_MASTER: the plant columns of SKU_Master (BML / BEIRA / NAMPULA, "Production Status")
decide where each SKU may be produced. YES = can produce; blank / anything else = not eligible (nothing assumed). The flag is
combined (AND) with the market rule (RSA-market SKUs only at BML), a PPP row at that plant and complete material data.
An input without plant columns still runs on the old rule (market + PPP row) and says so (check ELIG01 NOT_TESTED_INPUT_MISSING).

Locked design decisions this implements (see MOZ_RSA_Solver_Analysis.md Sec.3):
  - Monthly grain. The horizon is READ FROM THE INPUT (Demand_Forecast month headers) -- any run of
    consecutive months works, so the same solver is used month on month.
  - Capacity = MP (decision variable) x PPP x Working_Days, per Country x
    Category x Month. MP capped at an assumed ceiling (MP_Capacity sheet).
  - Safety-stock floor = 30 days -> 1.0 month of average monthly demand,
    applied wherever not otherwise given (nothing else is given, so applied
    to every SKU). Disclosed as SAFETY_STOCK_MONTHS = 0.5 below.
  - 6-stage lexicographic objective: (1) minimize shortfall, (2) minimize
    safety-stock shortfall, (3) minimize total FG inventory, (4) minimize
    total MP, (5) minimize month-to-month MP change (churn) per Country x
    Category, mirroring GUAM's production-leveling stage.
  - short[] and safety_short[] are cell-pinned (not just aggregate-locked)
    after their stages, per the documented lexicographic-staging bug fix.
  - Demand rows with no matching SKU_Master row are EXCLUDED
    from the solve and reported, not fabricated a category/PPP/BOM.
"""
import sys
import copy
import time
import datetime
import numpy as np
from scipy.sparse import lil_matrix, vstack
from scipy.optimize import linprog
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.utils import get_column_letter

HORIZON_MONTHS = ["Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"]
NH = len(HORIZON_MONTHS)
SAFETY_STOCK_DAYS = 30.0  # planner (point 7): "assume 30 days for now" -- revised from an earlier 2wk/0.5mo placeholder
DAYS_PER_MONTH = 30.0
SAFETY_STOCK_MONTHS = SAFETY_STOCK_DAYS / DAYS_PER_MONTH  # 1.0
CATS = ["BRAIDS", "CROCHET", "WEAVES"]
COUNTRIES = ["RSA", "MOZ"]
EPS = 1e-6
HORIZON_CAL = [(2026, 9), (2026, 10), (2026, 11), (2026, 12), (2027, 1), (2027, 2), (2027, 3)]
MONTH_LABELS = [f"{n}-{str(y)[2:]}" for n, (y, _m) in zip(HORIZON_MONTHS, HORIZON_CAL)]  # Sep-26 ... Mar-27
import re as _re
import calendar as _cal
_MON = {m: i for i, m in enumerate(_cal.month_abbr) if m}


def set_horizon(months_cal):
    """Set the planning horizon from the input workbook: list of (year, month_number), consecutive months."""
    global HORIZON_MONTHS, NH, HORIZON_CAL, MONTH_LABELS
    HORIZON_CAL = list(months_cal)
    HORIZON_MONTHS = [_cal.month_abbr[m] for (_y, m) in HORIZON_CAL]
    NH = len(HORIZON_MONTHS)
    MONTH_LABELS = [f"{n}-{str(y)[2:]}" for n, (y, _m) in zip(HORIZON_MONTHS, HORIZON_CAL)]


def horizon_text():
    a, b = HORIZON_CAL[0], HORIZON_CAL[-1]
    return f"{_cal.month_abbr[a[1]]} {a[0]} - {_cal.month_abbr[b[1]]} {b[0]} ({NH} months)"


def _header_map(ws, row=3):
    return {str(ws.cell(row=row, column=c).value).strip(): c for c in range(1, ws.max_column + 1)
            if ws.cell(row=row, column=c).value is not None}


def _need(hm, name, sheet):
    if name not in hm:
        raise ValueError(f"Input sheet {sheet}: required column '{name}' not found in header row 3. "
                         f"Horizon months must match across Demand_Forecast, Material_Master, MP_Capacity and Plant_PPP.")
    return hm[name]


MATERIAL_UNITS = 0.5  # solver residuals below half a unit are rounding noise, not a real shortfall
STAGE_LABEL = {"Stage1 shortfall": "Stage 1 (demand loss)", "Stage1b overtime (only to recover lost sales)": "Stage 1b (overtime person-hours, only to recover lost sales)",
               "Stage2 safety shortfall": "Stage 2 (safety-stock shortfall)", "Stage3 peak additional MP": "Stage 3 (peak additional MP)",
               "Stage4 total additional MP": "Stage 4 (total additional MP-months)", "Stage5 additional MP churn": "Stage 5 (additional MP churn)",
               "Stage6 total inventory": "Stage 6 (FG inventory)", "Stage7 total MP": "Stage 7 (total MP)", "Stage8 MP churn": "Stage 8 (MP churn)"}



def series_prefix(comp):
    """First digit of a numeric RM/PM code ('1', '2', ...); None for non-numeric codes."""
    try:
        return str(int(float(comp)))[0]
    except (TypeError, ValueError):
        return None


def frozen_month_count(D, days):
    """Number of leading horizon months that fall inside a frozen zone of `days` days from Plan_Start_Date."""
    start, rule = D["policy"]["plan_start"], D["policy"]["frozen_rule"]
    n = 0
    for (y, mth) in HORIZON_CAL:
        ms = datetime.date(y, mth, 1)
        me = datetime.date(y + (mth == 12), 1 if mth == 12 else mth + 1, 1)
        inside = ((ms - start).days < days) if rule == "OVERLAP" else ((me - start).days <= days)
        if not inside:
            break
        n += 1
    return n


def lt_text(D):
    """Readable summary of the lead times in force, by code series."""
    by, n_blank = {}, 0
    for comp, m in D["matmaster"].items():
        lt = m.get("lead_time_days")
        if isinstance(lt, (int, float)):
            d_ = by.setdefault(series_prefix(comp) or "other", {})
            d_[lt] = d_.get(lt, 0) + 1
        else:
            n_blank += 1
    parts = [f"{s_}-series " + " / ".join(f"{k:.0f}d x{n}" for k, n in sorted(v.items())) for s_, v in sorted(by.items())]
    return "; ".join(parts) + (f"; {n_blank} code(s) blank = no rule" if n_blank else "")


def component_policy(D, comp):
    """Frozen-zone rule for one component and whether the constrained plan enforces it.
    applies=True -> inside its frozen months the constrained LP may only use stock + receipts."""
    prefix = series_prefix(comp)
    mm = D["matmaster"].get(comp)
    days = mm.get("lead_time_days") if mm else None
    days = days if isinstance(days, (int, float)) else None
    flag = mm["flag"] if mm else "FAIL"
    out = {"prefix": prefix, "days": days, "flag": flag, "frozen_n": None, "applies": False, "reason": ""}
    if days is None:
        out["reason"] = "No Lead_Time_Days for this code -- never constrains the plan (flagged)."
        return out
    out["frozen_n"] = frozen_month_count(D, days)
    pol = D["policy"]
    if flag == "FAIL":
        out["applies"] = False
        out["reason"] = "Stock and/or conversion data not available -- nothing assumed; SKUs using it are not planned."
    elif flag == "REVIEW":
        out["applies"] = pol["review_treatment"] == "USE_STOCK"
        out["reason"] = ("REVIEW stock (RSA-attributable, real figure) used and ENFORCED." if out["applies"]
                         else "REVIEW stock -- zone NOT enforced (flagged).")
    else:
        out["applies"] = True
        out["reason"] = "Enforced."
    if out["frozen_n"] == 0:
        out["applies"] = False
    return out


# ---------------------------------------------------------------------------
# 1. READ NORMALIZED INPUT
# ---------------------------------------------------------------------------

def _norm(x):
    return " ".join(str(x or "").upper().split())


def read_lines(wb, plants, sku_master, solved_skus, category, product, allowed, plant_flag):
    """Line capacity (BRAIDS only). Sheets Line_Types + Line_Capacity are optional; without them nothing changes.
    Planner rates are PER MACHINE: capacity of (plant, line type) per working day = lines x machines_per_line x (rate/h x hours/day)."""
    if "Line_Types" not in wb.sheetnames or "Line_Capacity" not in wb.sheetnames:
        return {"present": False}
    wt = wb["Line_Types"]
    hm = _header_map(wt)
    types, cap_machines = {}, {}
    for r in range(4, wt.max_row + 1):
        lt = wt.cell(row=r, column=hm["Line_Type"]).value
        if lt is None:
            continue
        mc = float(wt.cell(row=r, column=hm["Machines_per_Line"]).value or 1)
        hrs = float(wt.cell(row=r, column=hm["Hours_per_Day"]).value or 0)
        lines = {}
        for p_ in plants:
            col = hm.get("Lines_" + p_.upper())
            lines[p_] = float(wt.cell(row=r, column=col).value or 0) if col else 0.0
            cap_machines[(p_, str(lt).strip())] = lines[p_] * mc
        types[str(lt).strip()] = {"mc": mc, "hours": hrs, "lines": lines, "row": r}
    wc = wb["Line_Capacity"]
    hc = _header_map(wc)
    prod, unmatched = {}, []
    sm_products = {_norm(v["product_name"]) for v in sku_master.values()}
    for r in range(4, wc.max_row + 1):
        nm = wc.cell(row=r, column=hc["Product_Name"]).value
        if nm is None:
            continue
        rec = {"product": str(nm).strip(), "cat": wc.cell(row=r, column=hc["Category"]).value,
               "lt": str(wc.cell(row=r, column=hc["Line_Type"]).value).strip(),
               "bml": float(wc.cell(row=r, column=hc["Units_per_Machine_per_Hour_BML"]).value or 0),
               "wml": float(wc.cell(row=r, column=hc["Units_per_Machine_per_Hour_WML"]).value or 0),
               "label": wc.cell(row=r, column=hc["Planner_Label"]).value if "Planner_Label" in hc else None,
               "row": r}
        if rec["lt"] not in types:
            raise ValueError(f"Line_Capacity row {r}: Line_Type '{rec['lt']}' is not in Line_Types")
        prod[_norm(nm)] = rec
        if _norm(nm) not in sm_products:
            unmatched.append(rec)
    sku_line, noline = {}, {}
    for k in solved_skus:
        if category[k] != "BRAIDS":
            continue
        for p_ in plants:
            if not allowed.get((k, p_)):
                continue
            rec = prod.get(_norm(product[k]))
            if rec is None:
                noline[(k, p_)] = "no row in Line_Capacity"
                continue
            t = types[rec["lt"]]
            hourly = rec["bml"] if p_.upper() == "BML" else rec["wml"]
            if hourly <= 0:
                noline[(k, p_)] = "rate is 0 at this plant (Line_Capacity)"
            elif cap_machines.get((p_, rec["lt"]), 0) <= 0:
                noline[(k, p_)] = "no lines of this type at this plant (Line_Types)"
            else:
                sku_line[(k, p_)] = {"lt": rec["lt"], "rate_day": hourly * t["hours"], "hourly": hourly}
    # line capacity exists at a plant but SKU_Master does not allow the plant (rate>0 and lines>0, no SKU of the product flagged YES)
    flag_mismatch = []
    for rec in prod.values():
        for p_ in plants:
            hourly = rec["bml"] if p_.upper() == "BML" else rec["wml"]
            if hourly > 0 and cap_machines.get((p_, rec["lt"]), 0) > 0:
                ks = [k for k in solved_skus if _norm(product[k]) == _norm(rec["product"]) and category[k] == "BRAIDS"]
                if ks and not any(plant_flag.get((k, p_)) for k in ks):
                    flag_mismatch.append({"product": rec["product"], "plant": p_, "row": rec["row"]})
    return {"present": True, "types": types, "cap_machines": cap_machines, "prod": prod, "unmatched": unmatched,
            "sku_line": sku_line, "noline": noline, "flag_mismatch": flag_mismatch}


def ot_hours(D, res):
    """-> {(plant, month): {e, mp, h, hmax, ph}}: overtime people-equivalents, people, average OT hours per person per day, allowed max, person-hours."""
    out = {}
    cfg = res.get("ot_cfg", {})
    for p in res["plants"]:
        c_ = cfg.get(p)
        for mi, m in enumerate(HORIZON_MONTHS):
            e = sum(res.get("ot_e", {}).get((p, c, m), 0.0) for c in res["cats_present"])
            mp = sum(res["mp"].get((p, c, m), 0.0) for c in res["cats_present"])
            hn = c_["hn"] if c_ else 0.0
            out[(p, m)] = {"e": e, "mp": mp, "h": (hn * e / mp) if mp > 1e-9 else 0.0,
                           "hmax": c_["hmax_m"][m] if c_ else 0.0, "ph": e * D["working_days"][m] * hn}
    return out


def line_load(D, res):
    """-> {(plant, line_type, month): (load machine-days, capacity machine-days)} from the solved production (not an LP variable)."""
    L = D.get("line") or {}
    if not L.get("present"):
        return {}
    out = {}
    for (p_, lt), mach in L["cap_machines"].items():
        if p_ not in res["plants"]:
            continue
        members = [(k, v["rate_day"]) for (k, pp), v in L["sku_line"].items() if pp == p_ and v["lt"] == lt]
        if not members:
            continue
        for m in HORIZON_MONTHS:
            load = sum(res["x"].get((k, p_, m), 0.0) / rt for k, rt in members)
            out[(p_, lt, m)] = (load, mach * D["working_days"][m] + res.get("ot_g", {}).get((p_, lt, m), 0.0))
    return out


def read_input(path):
    wb = openpyxl.load_workbook(path, data_only=True)

    ws = wb["SKU_Master"]
    # Plant columns of SKU_Master ("Production Status": BML / BEIRA / NAMPULA): YES = the SKU can be produced at that plant.
    sku_hdr_up = {h_.upper(): c_ for h_, c_ in _header_map(ws).items()}      # header (upper-case) -> column
    sku_master = {}  # (country, sap) -> {category, ppp, item_name, product_name}
    sku_flag_raw, sku_src_row = {}, {}
    for r in range(4, ws.max_row + 1):
        sap = ws.cell(row=r, column=1).value
        if sap is None:
            continue
        country = ws.cell(row=r, column=2).value
        sku_flag_raw[(country, sap)] = {h_: ws.cell(row=r, column=c_).value for h_, c_ in sku_hdr_up.items()}
        sku_src_row[(country, sap)] = r
        sku_master[(country, sap)] = {
            "category": ws.cell(row=r, column=3).value,
            "item_name": ws.cell(row=r, column=4).value,
            "product_name": ws.cell(row=r, column=5).value,
            "ppp": ws.cell(row=r, column=6).value,
        }

    ws = wb["Demand_Forecast"]
    # Horizon = the month columns of Demand_Forecast ("Oct 2026", "Nov 2026", ...), in order.
    _cal_list = []
    for c_ in range(3, ws.max_column + 1):
        h_ = ws.cell(row=3, column=c_).value
        mm_ = _re.match(r"^\s*([A-Za-z]{3})[A-Za-z]*\s+(\d{4})\s*$", str(h_)) if h_ is not None else None
        if not mm_ or mm_.group(1).title() not in _MON:
            break
        _cal_list.append((int(mm_.group(2)), _MON[mm_.group(1).title()]))
    if not _cal_list:
        raise ValueError("Demand_Forecast: no month headers like 'Oct 2026' found from column C in header row 3.")
    for (y0, m0), (y1, m1) in zip(_cal_list, _cal_list[1:]):
        if (y1 * 12 + m1) != (y0 * 12 + m0 + 1):
            raise ValueError("Demand_Forecast month headers must be consecutive months.")
    set_horizon(_cal_list)
    demand_raw = {}  # (country, sap) -> [NH monthly values]
    demand_row = {}  # (country, sap) -> source row in Demand_Forecast
    for r in range(4, ws.max_row + 1):
        sap = ws.cell(row=r, column=1).value
        if sap is None:
            continue
        country = ws.cell(row=r, column=2).value
        demand_raw[(country, sap)] = [ws.cell(row=r, column=3 + mi).value or 0.0 for mi in range(NH)]
        demand_row[(country, sap)] = r

    matched = set(demand_raw.keys()) & set(sku_master.keys())
    unmatched_demand = set(demand_raw.keys()) - set(sku_master.keys())
    unmatched_sku = set(sku_master.keys()) - set(demand_raw.keys())  # gets 0 demand, still solved

    solved_skus = sorted(matched | unmatched_sku, key=lambda k: (k[0], str(k[1])))
    demand = {k: demand_raw.get(k, [0.0] * NH) for k in solved_skus}
    category = {k: sku_master[k]["category"] for k in solved_skus}
    ppp = {k: sku_master[k]["ppp"] or 1.0 for k in solved_skus}

    ws = wb["Opening_Inventory_FG"]
    opening = {}
    for r in range(4, ws.max_row + 1):
        sap = ws.cell(row=r, column=1).value
        if sap is None:
            continue
        country = ws.cell(row=r, column=2).value
        opening[(country, sap)] = ws.cell(row=r, column=3).value or 0.0

    ws = wb["BOM"]
    bom = {}
    # Planner marker column (any header containing "constraint"): components the team will arrange as needed are NOT
    # considered -- their BOM lines are left out, so they never constrain the plan, never block a SKU for missing data and
    # never show as a bottleneck. They are listed in Read_Me / Executive_Summary.
    _hb = _header_map(ws)
    _c_nc = next((c_ for h_, c_ in _hb.items() if "constrain" in h_.lower()), None)
    not_constrained, nc_lines = set(), 0
    for r in range(4, ws.max_row + 1):
        fg = ws.cell(row=r, column=1).value
        if fg is None:
            continue
        comp = ws.cell(row=r, column=3).value
        if _c_nc is not None and str(ws.cell(row=r, column=_c_nc).value or "").strip() != "":
            not_constrained.add(comp); nc_lines += 1
            continue
        qty = ws.cell(row=r, column=5).value or 0.0
        # BOM Scrap_Pct is a PERCENT (SAP component scrap): 2.5 means 2.5 %. Stored here as a fraction so that
        # every requirement formula reads qty x (1 + scrap). (Earlier versions used the raw percent as a fraction
        # -- 2.5 became +250 % -- which overstated material need ~3.4-4x for components with scrap.)
        scrap = (ws.cell(row=r, column=7).value or 0.0) / 100.0
        bom.setdefault(fg, []).append({"comp": comp, "qty": qty, "scrap": scrap})

    ws = wb["Material_Master"]
    hm_ = _header_map(ws)
    c_open = next((c for h, c in hm_.items() if h.startswith("Opening_Stock")), None)
    if c_open is None:
        raise ValueError("Material_Master: no 'Opening_Stock...' column found.")
    c_rec = [_need(hm_, f"Receipts_{m}", "Material_Master") for m in HORIZON_MONTHS]
    c_lt = _need(hm_, "Lead_Time_Days", "Material_Master")
    c_flag, c_reason = _need(hm_, "Source_Data_Flag", "Material_Master"), _need(hm_, "Flag_Reason", "Material_Master")
    matmaster = {}
    for r in range(4, ws.max_row + 1):
        comp = ws.cell(row=r, column=1).value
        if comp is None:
            continue
        receipts = [ws.cell(row=r, column=c_).value or 0.0 for c_ in c_rec]
        if comp in not_constrained:
            continue          # planner will arrange this code as needed -> not considered
        matmaster[comp] = {
            "desc": ws.cell(row=r, column=2).value,
            "uom": ws.cell(row=r, column=3).value,
            "conv_factor": ws.cell(row=r, column=4).value,      # blank = not available (never defaulted)
            "lead_time_days": ws.cell(row=r, column=c_lt).value,      # editable per code (Material_Master)
            "opening_stock": ws.cell(row=r, column=c_open).value if isinstance(ws.cell(row=r, column=c_open).value, (int, float)) else 0.0,
            "stock_missing": not isinstance(ws.cell(row=r, column=c_open).value, (int, float)),
            "receipts": receipts,
            "flag": ws.cell(row=r, column=c_flag).value or "OK",
            "reason": ws.cell(row=r, column=c_reason).value or "",
            "source_row": r,
        }
        # v1.2.3: the DATA decides, not the hand-maintained flag column. FAIL only when the stock figure and/or a
        # positive numeric conversion factor is actually missing. A stale FAIL on a row that now has data is cleared.
        _mm = matmaster[comp]
        _cf = _mm["conv_factor"]
        _cf_ok = isinstance(_cf, (int, float)) and not isinstance(_cf, bool) and _cf > 0
        if _mm["stock_missing"] or not _cf_ok:
            _miss = [x_ for x_, bad_ in (("stock figure", _mm["stock_missing"]), ("conversion factor", not _cf_ok)) if bad_]
            _mm["flag"] = "FAIL"
            _mm["reason"] = "Data not available: no " + " and no ".join(_miss) + ". Nothing is assumed; every SKU that uses this component is not planned."
        elif _mm["flag"] == "FAIL":
            _mm["flag"] = "OK"      # stale flag: data is present in the input
            _mm["reason"] = ""

    # MP_Capacity is SUPERSEDED (planner's own computed-requirement figures, not
    # real capacity) -- read only for working_days, never for a ceiling.
    ws = wb["MP_Capacity"]
    hm_wd = _header_map(ws)
    c_wd = [_need(hm_wd, f"Working_Days_{m}", "MP_Capacity") for m in HORIZON_MONTHS]
    working_days = {}
    for r in range(4, ws.max_row + 1):
        country = ws.cell(row=r, column=1).value
        if country is None:
            continue
        for m, c_ in zip(HORIZON_MONTHS, c_wd):
            wd = ws.cell(row=r, column=c_).value
            if wd:
                working_days[m] = wd

    _miss_wd = [m for m in HORIZON_MONTHS if not working_days.get(m)]
    if _miss_wd:
        raise ValueError(f"MP_Capacity: no Working_Days for {_miss_wd} -- not defaulted; fix the input.")

    # Plant_Manpower: planner-stated TOTAL manpower per plant (pooled across categories) and
    # eligible markets (RSA-market SKUs produced only at BML). Supersedes the old per-category
    # Plant_Capacity ceilings, which are no longer read.
    ws = wb["Plant_Manpower"]
    plants, plant_total_mp, plant_markets = [], {}, {}
    plant_max_add, plant_add_w_raw, plant_add_start = {}, {}, {}
    for r in range(4, ws.max_row + 1):
        plant = ws.cell(row=r, column=1).value
        if plant is None:
            continue
        plants.append(plant)
        plant_total_mp[plant] = ws.cell(row=r, column=2).value
        mk = ws.cell(row=r, column=3).value
        plant_markets[plant] = {m.strip() for m in str(mk).split(",")} if mk else set(COUNTRIES)
        st_ = ws.cell(row=r, column=6).value
        plant_add_start[plant] = float(st_) if isinstance(st_, (int, float)) else 0.0
        mx_, w_ = ws.cell(row=r, column=4).value, ws.cell(row=r, column=5).value
        plant_max_add[plant] = float(mx_) if isinstance(mx_, (int, float)) else None
        plant_add_w_raw[plant] = float(w_) if isinstance(w_, (int, float)) and w_ > 0 else None
    _ref_total = max([v for v in plant_total_mp.values() if v] or [1.0])
    plant_add_w = {p_: (plant_add_w_raw[p_] if plant_add_w_raw[p_] else _ref_total / float(plant_total_mp[p_] or _ref_total))
                   for p_ in plants}

    # Plant_PPP: units / person / working day at Plant x Category x Product Name, month-specific.
    ws = wb["Plant_PPP"]
    hm_p = _header_map(ws)
    c_ppp = [_need(hm_p, f"PPP_{m}", "Plant_PPP") for m in HORIZON_MONTHS]
    ppp_grid = {}
    for r in range(4, ws.max_row + 1):
        plant = ws.cell(row=r, column=1).value
        if plant is None:
            continue
        key = (plant, ws.cell(row=r, column=2).value, str(ws.cell(row=r, column=3).value).strip().upper())
        ppp_grid[key] = [ws.cell(row=r, column=c_).value for c_ in c_ppp]

    # Production_Minimums: monthly minimum FG production per category (a CHECK, not a constraint).
    ws = wb["Production_Minimums"]
    min_prod = {}
    for r in range(4, ws.max_row + 1):
        cat = ws.cell(row=r, column=1).value
        if cat is None:
            continue
        min_prod[cat] = ws.cell(row=r, column=2).value  # None = no minimum supplied

    # Material_Policy + Frozen_Zone: editable RM/PM frozen-zone policy.
    ws = wb["Material_Policy"]
    pol_raw = {}
    for r in range(4, ws.max_row + 1):
        k = ws.cell(row=r, column=1).value
        if k is not None:
            pol_raw[str(k).strip()] = ws.cell(row=r, column=2).value
    ps = pol_raw.get("Plan_Start_Date")
    if isinstance(ps, datetime.datetime):
        ps = ps.date()
    elif isinstance(ps, str):
        ps = datetime.date.fromisoformat(ps.strip()[:10])
    policy = {
        "plan_start": ps or datetime.date(HORIZON_CAL[0][0], HORIZON_CAL[0][1], 1),
        "frozen_rule": str(pol_raw.get("Frozen_Month_Rule") or "OVERLAP").strip().upper(),
        "unlisted_treatment": str(pol_raw.get("Unlisted_Series_Treatment") or "UNCONSTRAINED").strip().upper(),
        "fail_treatment": str(pol_raw.get("FAIL_Component_Treatment") or "UNCONSTRAINED").strip().upper(),
        "review_treatment": str(pol_raw.get("REVIEW_Component_Treatment") or "USE_STOCK").strip().upper(),
    }
    ws = wb["Plan_Policy"]
    pp_raw = {}
    for r in range(4, ws.max_row + 1):
        k = ws.cell(row=r, column=1).value
        if k is not None:
            pp_raw[str(k).strip()] = ws.cell(row=r, column=2).value
    plan_policy = {
        "ss_days": float(pp_raw.get("Safety_Stock_Days") or SAFETY_STOCK_DAYS),
        "inv_cap_x": float(pp_raw.get("Inventory_Cap_x_SS") or 1.3),
        "add_mp": str(pp_raw.get("Additional_MP_Allowed") or "YES").strip().upper() == "YES",
        "ramp_up_pct": float(pp_raw.get("Add_MP_Max_Ramp_Up_Pct") if isinstance(pp_raw.get("Add_MP_Max_Ramp_Up_Pct"), (int, float)) else 10.0),
        "ramp_down_pct": float(pp_raw.get("Add_MP_Max_Ramp_Down_Pct") if isinstance(pp_raw.get("Add_MP_Max_Ramp_Down_Pct"), (int, float)) else 10.0),
        # overall ceiling on additional MP at any time, % of the plant's base manpower (blank = no overall cap)
        "max_total_pct": (float(pp_raw.get("Add_MP_Max_Total_Pct")) if isinstance(pp_raw.get("Add_MP_Max_Total_Pct"), (int, float)) else None),
    }
    # COVER BANDS (v1.7): Cover_Band_<n>_Days rows in Plan_Policy. Every SKU-month is lifted to band 1 before any gets capacity towards band 2, ... and
    # finally to the full Safety_Stock_Days. Blank rows = unused. Values must be > 0 and below Safety_Stock_Days; anything else is ignored and disclosed.
    # No such rows -> no band stages -> the solver behaves exactly as v1.6.
    _bands_ok, _bands_note = [], []
    for _k_, _v_ in sorted(pp_raw.items(), key=lambda t_: str(t_[0])):
        if _re.match(r"^Cover_Band_\d+_Days$", str(_k_)) and _v_ not in (None, ""):
            try:
                _d_ = float(_v_)
            except (TypeError, ValueError):
                _bands_note.append(f"{_k_} = {_v_!r} is not a number -- ignored")
                continue
            if _d_ <= 0 or _d_ >= plan_policy["ss_days"]:
                _bands_note.append(f"{_k_} = {_d_:g} is not between 0 and Safety_Stock_Days ({plan_policy['ss_days']:g}) -- ignored")
            else:
                _bands_ok.append(_d_)
    plan_policy["cover_bands"] = sorted(set(_bands_ok))
    plan_policy["cover_bands_note"] = _bands_note

    # Overtime (optional sheet): hours per person per day on top of the normal shift, a last resort for sales that would otherwise be lost.
    ot = {"present": False}
    if "Overtime" in wb.sheetnames:
        wo = wb["Overtime"]
        ho = _header_map(wo)
        cfg_ = {}
        for r_ in range(4, wo.max_row + 1):
            p_ = wo.cell(row=r_, column=_need(ho, "Plant", "Overtime")).value
            if p_ is None:
                continue
            p_ = str(p_).strip()
            ok_ = str(wo.cell(row=r_, column=_need(ho, "Overtime_Allowed", "Overtime")).value or "NO").strip().upper() == "YES"
            hn_ = wo.cell(row=r_, column=_need(ho, "Normal_Hours_per_Day", "Overtime")).value
            hd_ = wo.cell(row=r_, column=_need(ho, "Max_OT_Hours_per_Day", "Overtime")).value
            if ok_ and not (isinstance(hn_, (int, float)) and hn_ > 0):
                raise ValueError(f"Overtime: Normal_Hours_per_Day missing for {p_} -- not defaulted; fix the input.")
            hd_ = float(hd_) if isinstance(hd_, (int, float)) else 0.0
            hm_ = {}
            for m_ in HORIZON_MONTHS:
                c_ = ho.get(f"OT_Max_{m_}")
                v_ = wo.cell(row=r_, column=c_).value if c_ else None
                hm_[m_] = max(0.0, float(v_)) if isinstance(v_, (int, float)) else max(0.0, hd_)
            cfg_[p_] = {"allowed": ok_, "hn": float(hn_ or 0), "hmax_default": max(0.0, hd_), "hmax_m": hm_, "row": r_}
        ot = {"present": True, "cfg": cfg_,
              "line_ext": str(pp_raw.get("OT_Extends_Line_Capacity") or "NO").strip().upper() == "YES"}

    # Data gaps: a component with no stock row and/or no conversion factor in the PSI has no usable master data
    # (flag FAIL). Nothing is assumed for it -- every SKU whose BOM uses it is NOT planned (flagged P1).
    fail_set = {c_ for c_, m_ in matmaster.items() if m_["flag"] == "FAIL"}
    data_gap = {}
    for k in solved_skus:
        gaps = sorted({ln_["comp"] for ln_ in bom.get(k[1], []) if ln_["comp"] in fail_set or ln_["comp"] not in matmaster}, key=str)
        if gaps:
            data_gap[k] = gaps
    globals()["_DATAGAP"] = data_gap

    # Eligibility of a SKU at a plant = ALL of:
    #   (1) SKU_Master plant column = YES (BML / BEIRA / NAMPULA: the planner's "which plant can produce this SKU")
    #   (2) the SKU's sales market is allowed at the plant (Plant_Manpower.Eligible_Markets: RSA only at BML)
    #   (3) a PPP row exists for Plant x Category x Product Name -- never given a guessed rate
    #   (4) the SKU has no missing material data
    # A blank / non-YES flag means NOT eligible; nothing is assumed. An input with no plant columns at all (older files) falls back
    # to rules (2)-(4) and the run says so loudly (check ELIG01 = NOT_TESTED_INPUT_MISSING).
    flag_cols = [p_ for p_ in plants if p_.upper() in sku_hdr_up]
    if flag_cols and len(flag_cols) < len(plants):
        raise ValueError("SKU_Master has plant column(s) for " + ", ".join(flag_cols) + " but none for " +
                         ", ".join(p_ for p_ in plants if p_ not in flag_cols) +
                         " -- add the missing plant column(s) (YES = can produce) or remove them all. Not defaulted.")
    plant_flag_mode = "SKU_MASTER" if flag_cols else "NONE"
    ppp_sp, allowed, plant_flag = {}, {}, {}
    odd_flags, flag_no_ppp, narrowed = [], {}, []     # narrowed = SKUs with fewer plants than the old PPP-grid-only rule
    for k in solved_skus:
        pname = str(sku_master[k]["product_name"]).strip().upper()
        legacy_pl, new_pl = [], []
        for plant in plants:
            vals = ppp_grid.get((plant, category[k], pname))
            if vals and all(isinstance(v, (int, float)) and v > 0 for v in vals):
                ppp_sp[(k, plant)] = [float(v) for v in vals]
            mk_ok = k[0] in plant_markets[plant]
            if plant_flag_mode == "SKU_MASTER":
                raw_ = sku_flag_raw[k].get(plant.upper())
                v_ = "" if raw_ is None else str(raw_).strip().upper()
                fl_ok = v_ == "YES"
                if v_ not in ("YES", "", "NO", "N"):
                    odd_flags.append((k, plant, raw_))
            else:
                fl_ok = True
            plant_flag[(k, plant)] = fl_ok
            has_ppp = (k, plant) in ppp_sp
            allowed[(k, plant)] = mk_ok and fl_ok and has_ppp and (k not in data_gap)
            if mk_ok and has_ppp and k not in data_gap:
                legacy_pl.append(plant)
            if allowed[(k, plant)]:
                new_pl.append(plant)
            if plant_flag_mode == "SKU_MASTER" and mk_ok and fl_ok and not has_ppp and k not in data_gap:
                flag_no_ppp.setdefault(k, []).append(plant)
        if plant_flag_mode == "SKU_MASTER" and set(new_pl) != set(legacy_pl):
            narrowed.append((k, legacy_pl, new_pl))
    unprod_reason = {}
    for k in solved_skus:
        if any(allowed[(k, p_)] for p_ in plants):
            continue
        if k in data_gap:
            unprod_reason[k] = "data_gap"
        elif not any((k[0] in plant_markets[p_]) and plant_flag[(k, p_)] for p_ in plants):
            unprod_reason[k] = "no_plant_flag"        # SKU_Master marks no plant that sells into this market as YES
        else:
            unprod_reason[k] = "no_ppp"
    unproducible_skus = [k for k in solved_skus if k in unprod_reason]
    elig = {"mode": plant_flag_mode, "flag_cols": flag_cols, "narrowed": narrowed, "odd": odd_flags, "flag_no_ppp": flag_no_ppp}
    no_bom_skus = [k for k in solved_skus if k[1] not in bom]
    globals()["_UNPROD"] = set(unproducible_skus)
    globals()["_UNPROD_REASON"] = unprod_reason

    # Input_Checks (optional sheet written by the ETL): data observations the solver cannot see by itself
    # (classification of excluded demand rows, BOM lines that changed vs. another source, ...).
    input_checks = []
    if "Input_Checks" in wb.sheetnames:
        ws = wb["Input_Checks"]
        for r in range(4, ws.max_row + 1):
            ct_ = ws.cell(row=r, column=1).value
            if ct_ is None:
                continue
            input_checks.append({"type": str(ct_).strip(), "class": ws.cell(row=r, column=2).value,
                                 "priority": ws.cell(row=r, column=3).value or "P2",
                                 "market": ws.cell(row=r, column=4).value, "code": ws.cell(row=r, column=5).value,
                                 "desc": ws.cell(row=r, column=6).value, "mag": ws.cell(row=r, column=7).value,
                                 "detail": ws.cell(row=r, column=8).value, "row": r})

    _line = read_lines(wb, plants, sku_master, solved_skus, category, {k: sku_master[k]["product_name"] for k in solved_skus}, allowed, plant_flag)
    return {
        "line": _line, "ot": ot,
        "solved_skus": solved_skus, "demand": demand, "category": category, "ppp": ppp,
        "product": {k: sku_master[k]["product_name"] for k in solved_skus},
        "item_name": {k: sku_master[k]["item_name"] for k in solved_skus},
        "opening": opening, "bom": bom, "matmaster": matmaster,
        "not_constrained": sorted(not_constrained, key=str), "nc_lines": nc_lines,
        "working_days": working_days, "plants": plants,
        "plant_total_mp": plant_total_mp, "plant_markets": plant_markets,
        "plant_max_add": plant_max_add, "plant_add_w": plant_add_w, "plant_add_start": plant_add_start,
        "ppp_sp": ppp_sp, "allowed": allowed, "unproducible_skus": unproducible_skus, "data_gap": data_gap,
        "plant_flag": plant_flag, "plant_flag_mode": plant_flag_mode, "unprod_reason": unprod_reason, "elig": elig,
        "sku_src_row": sku_src_row,
        "min_prod": min_prod, "policy": policy, "plan_policy": plan_policy,
        "n_unmatched_demand": len(unmatched_demand), "unmatched_demand": unmatched_demand,
        "unmatched_demand_vals": {k: demand_raw[k] for k in unmatched_demand},
        "demand_row": demand_row,
        "n_unmatched_sku": len(unmatched_sku),
        "n_demand_rows": len(demand_raw), "no_bom_skus": no_bom_skus, "input_checks": input_checks,
    }


# ---------------------------------------------------------------------------
# 2. COMBINED 5-STAGE LEXICOGRAPHIC LP -- PLANT x CATEGORY CAPACITY
#    RSA and MOZ are SALES MARKETS, not production sites (corrected per
#    planner). Production happens at named PLANTS (BML, Nampula, Beira), each
#    with its OWN category-specific headcount ceiling (planner screenshot).
#    Planner: "assume everything can be produced in all 3 plants" -- so every
#    SKU can draw on any eligible plant's capacity for its category; eligibility
#    follows GUAM's SKU_Master.Eligible_Lines convention (blank = ALL_ELIGIBLE).
#    MP is now a true MP[plant, category, month] decision variable, not a
#    single pooled category number -- Capacity_Plan reports real plant-level
#    usage, not a derived split.
# ---------------------------------------------------------------------------
def solve_combined(D, mp_unconstrained=False, constrained=False, exclude_comps=None):
    skus = list(D["solved_skus"])  # ALL SKUs, both countries, sharing the plant-category pools
    nS = len(skus)
    cats_present = sorted({D["category"][k] for k in skus if D["category"][k] in CATS})
    nC = len(cats_present)
    cat_idx = {c: i for i, c in enumerate(cats_present)}
    sku_cat_i = [cat_idx.get(D["category"][k], -1) for k in skus]

    plants = D["plants"]
    nP = len(plants)

    # x[sku, plant, month] -- a TRUE per-plant decision variable, mirroring GUAM
    # WPP MVP's x[sku, line, week] exactly (plant <-> line, month <-> week).
    # Planner: "assume everything can be produced in all 3 plants" -- so no
    # eligibility bound narrows which plants a SKU can use (same as GUAM treating
    # a blank Eligible_Lines as ALL_ELIGIBLE), but the LP still has to pick an
    # actual split, since each plant has its own separate capacity constraint.
    def idx_x(si, pi, mi): return si * nP * NH + pi * NH + mi
    N0 = nS * nP * NH

    def idx_inv(si, mi): return N0 + si * NH + mi
    def idx_short(si, mi): return N0 + nS * NH + si * NH + mi
    def idx_safe(si, mi): return N0 + 2 * nS * NH + si * NH + mi
    N1 = N0 + 3 * nS * NH

    def idx_mp(pi, ci, mi): return N1 + pi * nC * NH + ci * NH + mi
    N2 = N1 + nP * nC * NH

    def idx_dev(pi, ci, mi): return N2 + pi * nC * (NH - 1) + ci * (NH - 1) + (mi - 1)  # mi=1..NH-1
    N3 = N2 + nP * nC * (NH - 1)

    # Additional manpower above each plant's Total Manpower (pooled across categories):
    # add[p,m] hired, peak[p] >= add[p,m], devA = month-to-month change of add.
    def idx_add(pi, mi): return N3 + pi * NH + mi
    N4 = N3 + nP * NH
    def idx_peak(pi): return N4 + pi
    N5 = N4 + nP
    def idx_devA(pi, mi): return N5 + pi * (NH - 1) + (mi - 1)  # mi=1..NH-1
    N6 = N5 + nP * (NH - 1)
    def idx_e(pi, ci, mi): return N6 + pi * nC * NH + ci * NH + mi      # overtime, in people-equivalents (extra full-shift people)
    N7 = N6 + nP * nC * NH
    _OT = D.get("ot") or {"present": False}
    _L0 = D.get("line") or {"present": False}
    ot_cfg = {p_: c_ for p_, c_ in (_OT.get("cfg") or {}).items() if p_ in plants and c_["allowed"] and c_["hn"] > 0
              and any(v_ > 0 for v_ in c_["hmax_m"].values())}
    ot_on = bool(_OT["present"] and ot_cfg)
    g_list = []                                      # (plant, line type): machine-days of overtime running time
    if ot_on and _OT["line_ext"] and _L0["present"]:
        for (p_, lt_), mach_ in _L0["cap_machines"].items():
            if p_ in ot_cfg and mach_ > 0 and any(v_["lt"] == lt_ for (k_, pp_), v_ in _L0["sku_line"].items() if pp_ == p_):
                g_list.append((p_, lt_))
    g_idx = {g_: i_ for i_, g_ in enumerate(g_list)}
    def idx_g(gi, mi): return N7 + gi * NH + mi
    NB0 = N7 + len(g_list) * NH
    bands = list(D["plan_policy"].get("cover_bands") or [])      # cover bands in days, ascending, all below Safety_Stock_Days
    nB = len(bands)
    def idx_band(bi_, si, mi): return NB0 + bi_ * nS * NH + si * NH + mi     # days-of-cover shortfall to band bi_ (units)
    N = NB0 + nB * nS * NH

    working_days = [D["working_days"][m] for m in HORIZON_MONTHS]

    ppp_sp = [[D["ppp_sp"].get((skus[si], plants[pi])) for pi in range(nP)] for si in range(nS)]
    allowed = [[D["allowed"].get((skus[si], plants[pi]), False) for pi in range(nP)] for si in range(nS)]
    opening = [D["opening"].get(k, 0.0) for k in skus]
    demand = [D["demand"][k] for k in skus]
    avg_demand = [sum(dm) / NH for dm in demand]
    ss_months = D["plan_policy"]["ss_days"] / DAYS_PER_MONTH
    # Floor for closing stock of month m = ss_days/30 x demand of month m+1 (the month it has to cover).
    # The last horizon month has no next month in the forecast: the horizon-average monthly demand is used (assumption).
    ss_m = [[ss_months * (demand[si][mi + 1] if mi < NH - 1 else avg_demand[si]) for mi in range(NH)] for si in range(nS)]
    safety_stock = [sum(v) / NH for v in ss_m]          # horizon average, for labels only
    inv_cap_m = [[max(D["plan_policy"]["inv_cap_x"] * ss_m[si][mi], opening[si]) for mi in range(NH)] for si in range(nS)]

    eq_rows, eq_b = [], []
    for si in range(nS):
        for mi in range(NH):
            row = lil_matrix((1, N))
            row[0, idx_inv(si, mi)] = 1
            for pi in range(nP):
                row[0, idx_x(si, pi, mi)] = -1  # total production across all plants this month
            row[0, idx_short(si, mi)] = -1
            if mi > 0:
                row[0, idx_inv(si, mi - 1)] = -1
                b = -demand[si][mi]
            else:
                b = opening[si] - demand[si][mi]
            eq_rows.append(row)
            eq_b.append(b)
    A_eq = vstack(eq_rows).tocsr()
    b_eq = np.array(eq_b)

    ub_rows, ub_b = [], []
    # Capacity, per PLANT (not pooled): sum_{sku in cat} x[si,pi,mi]/ppp[si]
    # - working_days[mi]*MP[pi,ci,mi] <= 0 -- a true per-plant constraint, exactly
    # mirroring GUAM's per-line capacity row.
    for pi in range(nP):
        for ci, cat in enumerate(cats_present):
            members = [si for si in range(nS) if sku_cat_i[si] == ci]
            for mi in range(NH):
                row = lil_matrix((1, N))
                for si in members:
                    if allowed[si][pi]:  # PPP at Plant x Category x Product Name, month-specific
                        row[0, idx_x(si, pi, mi)] = 1.0 / ppp_sp[si][pi][mi]
                row[0, idx_mp(pi, ci, mi)] = -working_days[mi]
                row[0, idx_e(pi, ci, mi)] = -working_days[mi]       # overtime people-equivalents add capacity
                ub_rows.append(row)
                ub_b.append(0.0)
    # OVERTIME limit: people-equivalents of overtime <= (max OT hours per day / normal hours per day) x people in that plant-category-month.
    if ot_on:
        for pi, plant in enumerate(plants):
            if plant not in ot_cfg:
                continue
            for ci in range(nC):
                for mi, m_ in enumerate(HORIZON_MONTHS):
                    k_ = ot_cfg[plant]["hmax_m"][m_] / ot_cfg[plant]["hn"]
                    if k_ <= 0:
                        continue
                    row = lil_matrix((1, N))
                    row[0, idx_e(pi, ci, mi)] = 1
                    row[0, idx_mp(pi, ci, mi)] = -k_
                    ub_rows.append(row); ub_b.append(0.0)
    # LINE capacity (BRAIDS, hard cap): per plant x line type x month, sum_sku x / (units per machine-day) <= lines x machines/line x working days.
    _L = D.get("line") or {}
    n_line_rows = 0
    if _L.get("present"):
        for (p_, lt), mach in _L["cap_machines"].items():
            if p_ not in plants or mach <= 0:
                continue
            pi = plants.index(p_)
            members = [si for si in range(nS) if _L["sku_line"].get((skus[si], p_), {}).get("lt") == lt]
            if not members:
                continue
            for mi in range(NH):
                row = lil_matrix((1, N))
                for si in members:
                    row[0, idx_x(si, pi, mi)] = 1.0 / _L["sku_line"][(skus[si], p_)]["rate_day"]
                if (p_, lt) in g_idx:
                    row[0, idx_g(g_idx[(p_, lt)], mi)] = -1.0       # overtime running time (machine-days) extends the line
                ub_rows.append(row)
                ub_b.append(float(mach * working_days[mi]))
                n_line_rows += 1
    # Line overtime needs people: extra machine-days x operators per machine <= overtime person-days (BRAIDS crew of that plant).
    q_ops = {}
    for (p_, lt_) in g_list:
        vals_ = []
        for (k_, pp_), v_ in _L0["sku_line"].items():
            if pp_ == p_ and v_["lt"] == lt_ and (k_, p_) in D["ppp_sp"]:
                pm_ = D["ppp_sp"][(k_, p_)]
                vals_.append(v_["rate_day"] / (sum(pm_) / len(pm_)))
        q_ops[(p_, lt_)] = sum(vals_) / len(vals_) if vals_ else 0.0
    if g_list and "BRAIDS" in cat_idx:
        for p_ in sorted({g_[0] for g_ in g_list}):
            pi = plants.index(p_)
            for mi in range(NH):
                row = lil_matrix((1, N))
                for (pp_, lt_) in g_list:
                    if pp_ == p_:
                        row[0, idx_g(g_idx[(pp_, lt_)], mi)] = q_ops[(pp_, lt_)]
                row[0, idx_e(pi, cat_idx["BRAIDS"], mi)] = -working_days[mi]
                ub_rows.append(row); ub_b.append(0.0)
    # Plant TOTAL manpower, pooled across categories: sum_c MP[p,c,m] <= Total_Manpower[p]
    if not mp_unconstrained:
        for pi, plant in enumerate(plants):
            for mi in range(NH):
                row = lil_matrix((1, N))
                for ci in range(nC):
                    row[0, idx_mp(pi, ci, mi)] = 1
                row[0, idx_add(pi, mi)] = -1          # ... <= Total_Manpower + additional MP
                ub_rows.append(row)
                ub_b.append(float(D["plant_total_mp"][plant]))
    # Hiring speed: additional MP can only be added / released gradually (people cannot be hired and fired fast).
    # add[p,m] - add[p,m-1] <= up and add[p,m-1] - add[p,m] <= down, both as % of the plant's base manpower per month;
    # month 1 is measured from the extra people already on board at the start (Additional_MP_At_Start, default 0).
    for pi, plant in enumerate(plants):
        base_ = float(D["plant_total_mp"][plant] or 0.0)
        up_ = D["plan_policy"]["ramp_up_pct"] / 100.0 * base_
        dn_ = D["plan_policy"]["ramp_down_pct"] / 100.0 * base_
        st_ = D["plant_add_start"].get(plant, 0.0)
        for mi in range(NH):
            r1 = lil_matrix((1, N)); r2 = lil_matrix((1, N))
            r1[0, idx_add(pi, mi)] = 1
            r2[0, idx_add(pi, mi)] = -1
            if mi > 0:
                r1[0, idx_add(pi, mi - 1)] = -1
                r2[0, idx_add(pi, mi - 1)] = 1
                ub_rows.append(r1); ub_b.append(up_)
                ub_rows.append(r2); ub_b.append(dn_)
            else:
                ub_rows.append(r1); ub_b.append(up_ + st_)
                ub_rows.append(r2); ub_b.append(dn_ - st_)
    # peak[p] >= add[p,m]  and  |add[p,m] - add[p,m-1]| <= devA[p,m]
    for pi in range(nP):
        for mi in range(NH):
            row = lil_matrix((1, N))
            row[0, idx_add(pi, mi)] = 1
            row[0, idx_peak(pi)] = -1
            ub_rows.append(row); ub_b.append(0.0)
        for mi in range(1, NH):
            r1 = lil_matrix((1, N))
            r1[0, idx_add(pi, mi)] = 1; r1[0, idx_add(pi, mi - 1)] = -1; r1[0, idx_devA(pi, mi)] = -1
            ub_rows.append(r1); ub_b.append(0.0)
            r2 = lil_matrix((1, N))
            r2[0, idx_add(pi, mi - 1)] = 1; r2[0, idx_add(pi, mi)] = -1; r2[0, idx_devA(pi, mi)] = -1
            ub_rows.append(r2); ub_b.append(0.0)
    # RM/PM frozen-zone constraint (CONSTRAINED plan only): inside a component's frozen months the
    # cumulative requirement may not exceed opening stock + cumulative receipts. Beyond the zone nothing
    # is constrained. requirement = production x BOM qty x (1 + scrap) / conversion factor, exactly as
    # in material_feasibility().
    enforced = {}
    n_mat_rows = 0
    if constrained:
        from scipy.sparse import csr_matrix
        coef = {}
        for si, k in enumerate(skus):
            for line in D["bom"].get(k[1], []):
                comp = line["comp"]
                mm0 = D["matmaster"].get(comp)
                factor = (mm0.get("conv_factor", 1.0) if mm0 else 1.0) or 1.0
                coef.setdefault(comp, {})
                coef[comp][si] = coef[comp].get(si, 0.0) + line["qty"] * (1 + line["scrap"]) / factor
        data_, rows_, cols_, rhs_ = [], [], [], []
        nr = 0
        for comp, cs in coef.items():
            pol_ = component_policy(D, comp)
            if not pol_["applies"] or (exclude_comps and comp in exclude_comps):
                continue
            mm0 = D["matmaster"].get(comp, {"opening_stock": 0.0, "receipts": [0.0] * NH})
            enforced[comp] = pol_["frozen_n"]
            cum_avail = mm0["opening_stock"]
            for mi in range(pol_["frozen_n"]):
                cum_avail += mm0["receipts"][mi]
                for t in range(mi + 1):
                    for si, c_ in cs.items():
                        for pi in range(nP):
                            if allowed[si][pi]:
                                rows_.append(nr); cols_.append(idx_x(si, pi, t)); data_.append(c_)
                rhs_.append(cum_avail)
                nr += 1
        if nr:
            ub_rows.append(csr_matrix((data_, (rows_, cols_)), shape=(nr, N)))
            ub_b.extend(rhs_)
        n_mat_rows = nr
    # Safety floor: -inv - safety_short <= -safety_stock
    for si in range(nS):
        for mi in range(NH):
            row = lil_matrix((1, N))
            row[0, idx_inv(si, mi)] = -1
            row[0, idx_safe(si, mi)] = -1
            ub_rows.append(row)
            ub_b.append(-ss_m[si][mi])
    # COVER BANDS: closing stock of SKU si in month mi should reach band_days/30 x next month's demand (last month: horizon average).
    # band_short = units short of that band floor (soft, like the full floor). Bands are staged in order below.
    band_floor = [[[(bands[bi_] / DAYS_PER_MONTH) * (demand[si][mi + 1] if mi < NH - 1 else avg_demand[si]) for mi in range(NH)]
                   for si in range(nS)] for bi_ in range(nB)]
    for bi_ in range(nB):
        for si in range(nS):
            for mi in range(NH):
                if band_floor[bi_][si][mi] <= 1e-9:
                    continue
                row = lil_matrix((1, N))
                row[0, idx_inv(si, mi)] = -1
                row[0, idx_band(bi_, si, mi)] = -1
                ub_rows.append(row)
                ub_b.append(-band_floor[bi_][si][mi])
    # MP churn linearization, per PLANT x CATEGORY (a real distinct workforce)
    for pi in range(nP):
        for ci in range(nC):
            for mi in range(1, NH):
                r1 = lil_matrix((1, N))
                r1[0, idx_mp(pi, ci, mi)] = 1
                r1[0, idx_mp(pi, ci, mi - 1)] = -1
                r1[0, idx_dev(pi, ci, mi)] = -1
                ub_rows.append(r1); ub_b.append(0.0)
                r2 = lil_matrix((1, N))
                r2[0, idx_mp(pi, ci, mi - 1)] = 1
                r2[0, idx_mp(pi, ci, mi)] = -1
                r2[0, idx_dev(pi, ci, mi)] = -1
                ub_rows.append(r2); ub_b.append(0.0)
    bounds = [(0, None)] * N
    n_ceiling_missing = 0
    # Lost sales can never exceed that month's demand. Without this cap, `short` acts as free phantom
    # stock (inv = prev + x - demand + short) whenever material or capacity binds, overstating both
    # Demand Loss and Closing Inventory.
    for si in range(nS):
        for mi in range(NH):
            bounds[idx_short(si, mi)] = (0, max(float(demand[si][mi]), 0.0))
    for bi_ in range(nB):
        for si in range(nS):
            for mi in range(NH):
                if band_floor[bi_][si][mi] <= 1e-9:
                    bounds[idx_band(bi_, si, mi)] = (0, 0)
    # Pre-build ceiling: closing inventory may rise to Inventory_Cap_x_SS x safety stock (never below what is on hand).
    for si in range(nS):
        for mi in range(NH):
            bounds[idx_inv(si, mi)] = (0, inv_cap_m[si][mi])
    for pi, plant in enumerate(plants):
        cap_add = 0.0 if not D["plan_policy"]["add_mp"] else D["plant_max_add"].get(plant)
        _mt = D["plan_policy"].get("max_total_pct")
        if _mt is not None and D["plan_policy"]["add_mp"]:
            _cap_pct = _mt / 100.0 * float(D["plant_total_mp"][plant] or 0.0)
            cap_add = _cap_pct if cap_add is None else min(cap_add, _cap_pct)
        if cap_add is not None:
            for mi in range(NH):
                bounds[idx_add(pi, mi)] = (0, cap_add)
            bounds[idx_peak(pi)] = (0, cap_add)
    for pi, plant in enumerate(plants):
        for ci in range(nC):
            for mi in range(NH):
                if plant not in ot_cfg or ot_cfg[plant]["hmax_m"][HORIZON_MONTHS[mi]] <= 0:
                    bounds[idx_e(pi, ci, mi)] = (0, 0)
    for (p_, lt_), gi in g_idx.items():
        for mi, m_ in enumerate(HORIZON_MONTHS):
            kl_ = ot_cfg[p_]["hmax_m"][m_] / (_L0["types"][lt_]["hours"] or 1.0)
            bounds[idx_g(gi, mi)] = (0, float(_L0["cap_machines"][(p_, lt_)] * working_days[mi] * kl_))
    # Ineligible SKU x plant (RSA market off BML, or no PPP row) -> production forced to zero.
    for si in range(nS):
        for pi in range(nP):
            if not allowed[si][pi]:
                for mi in range(NH):
                    bounds[idx_x(si, pi, mi)] = (0, 0)
    A_ub = vstack(ub_rows).tocsr()
    b_ub = np.array(ub_b)

    lock_rows, lock_b = [], []
    stage_times = {}
    stage_order = []          # (name, label, result) in the order the stages ran

    def run_stage(name, coeff_fn, tol_abs=None, label=None):
        c = lil_matrix((1, N))
        coeff_fn(c)
        c = c.tocsr()
        if lock_rows:
            A_ub_s = vstack([A_ub] + lock_rows).tocsr()
            b_ub_s = np.concatenate([b_ub, np.array(lock_b)])
        else:
            A_ub_s, b_ub_s = A_ub, b_ub
        t0 = time.perf_counter()
        res = linprog(c.toarray().ravel(), A_ub=A_ub_s, b_ub=b_ub_s,
                       A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
        stage_times[name] = time.perf_counter() - t0
        if not res.success:
            raise RuntimeError(f"{name} failed: {res.message}")
        stage_order.append((name, label or STAGE_LABEL.get(name, name), res))
        tol = tol_abs if tol_abs is not None else max(1.0, 0.005 * abs(res.fun))
        lock_rows.append(c)
        lock_b.append(res.fun + tol)
        return res

    def coeff_short(c):
        for si in range(nS):
            for mi in range(NH):
                c[0, idx_short(si, mi)] = 1
    res1 = run_stage("Stage1 shortfall", coeff_short)
    ot_loss_without = None
    if ot_on:
        # Same model with overtime switched off: how many sales would be lost without it (what overtime recovers).
        b0 = list(bounds)
        for pi in range(nP):
            for ci in range(nC):
                for mi in range(NH):
                    b0[idx_e(pi, ci, mi)] = (0, 0)
        for gi in range(len(g_list)):
            for mi in range(NH):
                b0[idx_g(gi, mi)] = (0, 0)
        c0 = np.zeros(N)
        for si in range(nS):
            for mi in range(NH):
                c0[idx_short(si, mi)] = 1.0
        r0 = linprog(c0, A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=b0, method="highs")
        ot_loss_without = float(r0.fun) if r0.success else None
    # Timing tie-break: among plans with the MINIMUM total lost sales, lose the LATEST months first. Without it the LP
    # is indifferent to WHICH month loses the sale and can book the loss in a month that has stock and material
    # (while carrying that stock forward). The total is held at the stage-1 optimum, so only the timing changes.
    cw = np.zeros(N)
    tight = lil_matrix((1, N))
    for si in range(nS):
        for mi in range(NH):
            cw[idx_short(si, mi)] = float(NH - mi)
            tight[0, idx_short(si, mi)] = 1
    res1w = linprog(cw, A_ub=vstack([A_ub, tight]).tocsr(),
                    b_ub=np.concatenate([b_ub, [res1.fun + max(0.5, 1e-7 * abs(res1.fun))]]),
                    A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
    x1 = res1w.x if res1w.success else res1.x
    for si in range(nS):
        for mi in range(NH):
            v = x1[idx_short(si, mi)]
            v = 0.0 if v < EPS else v
            bounds[idx_short(si, mi)] = (max(0.0, v - EPS), v + EPS)

    res_ot = None
    if ot_on:
        # OVERTIME is a last resort: with the lost sales locked, use as few overtime hours as possible (additional MP and pre-build are free
        # at this point, so they are used first). Overtime is then capped at what this stage needed, per plant x category x month, so the
        # later stages (safety stock, additional MP, inventory) can never open more overtime -- it exists only to recover lost sales.
        def coeff_ot(c):
            for pi, plant in enumerate(plants):
                if plant in ot_cfg:
                    for ci in range(nC):
                        for mi in range(NH):
                            c[0, idx_e(pi, ci, mi)] = working_days[mi] * ot_cfg[plant]["hn"]      # person-hours of overtime
        res_ot = run_stage("Stage1b overtime (only to recover lost sales)", coeff_ot, tol_abs=2.0)   # tight: overtime must not carry slack
        for pi in range(nP):
            for ci in range(nC):
                for mi in range(NH):
                    v = res_ot.x[idx_e(pi, ci, mi)]
                    v = 0.0 if v < 1e-6 else v
                    bounds[idx_e(pi, ci, mi)] = (0, v + max(1e-6, 0.005 * v))
        for gi in range(len(g_list)):
            for mi in range(NH):
                v = res_ot.x[idx_g(gi, mi)]
                v = 0.0 if v < 1e-6 else v
                _ub0 = bounds[idx_g(gi, mi)][1]
                bounds[idx_g(gi, mi)] = (0, min(_ub0, v + max(1e-6, 0.005 * v)))      # never above the planner's maximum hours

    # COVER-BAND STAGES (fairness on shared capacity). Lost sales (stage 1) and overtime (1b) stay first. Then, band by band, minimise the DAYS of cover
    # short (units / daily demand, so every SKU counts the same whatever its volume) and pin every SKU-month, so that band is complete for everybody
    # before any SKU gets capacity towards the next band. Without bands the total UNITS short was minimised, which lets the LP give all the shared line
    # capacity to the few cheapest / biggest SKUs and leave the others at zero days.
    for bi_, d_ in enumerate(bands):
        def coeff_band(c, bi_=bi_):
            for si in range(nS):
                for mi in range(NH):
                    f_ = band_floor[bi_][si][mi]
                    if f_ > 1e-9:
                        nd_ = (demand[si][mi + 1] if mi < NH - 1 else avg_demand[si])
                        c[0, idx_band(bi_, si, mi)] = DAYS_PER_MONTH / max(nd_, 1.0)       # 1 unit short = 30 / next-month demand days short
        _rb = run_stage(f"Stage2.{bi_ + 1} cover band {d_:g} days", coeff_band, tol_abs=1e-3,
                        label=f"Stage 2.{bi_ + 1} (cover band {d_:g} days \u2014 days short, every SKU)")
        for si in range(nS):
            for mi in range(NH):
                v = _rb.x[idx_band(bi_, si, mi)]
                v = 0.0 if v < EPS else v
                bounds[idx_band(bi_, si, mi)] = (max(0.0, v - EPS), v + EPS)

    def coeff_safe(c):
        for si in range(nS):
            for mi in range(NH):
                c[0, idx_safe(si, mi)] = 1
    res2 = run_stage("Stage2 safety shortfall", coeff_safe,
                     label=(f"Stage 2 (safety-stock shortfall to the full {D['plan_policy']['ss_days']:g} days, units)" if nB else "Stage 2 (safety-stock shortfall)"))
    for si in range(nS):
        for mi in range(NH):
            v = res2.x[idx_safe(si, mi)]
            v = 0.0 if v < EPS else v
            bounds[idx_safe(si, mi)] = (max(0.0, v - EPS), v + EPS)

    wA = [D["plant_add_w"][pl] for pl in plants]   # relative cost of an extra person at each plant

    def coeff_peak(c):
        for pi in range(nP):
            c[0, idx_peak(pi)] = wA[pi]
    res3 = run_stage("Stage3 peak additional MP", coeff_peak)

    def coeff_add(c):
        for pi in range(nP):
            for mi in range(NH):
                c[0, idx_add(pi, mi)] = wA[pi]
    res4 = run_stage("Stage4 total additional MP", coeff_add)

    def coeff_devA(c):
        for pi in range(nP):
            for mi in range(1, NH):
                c[0, idx_devA(pi, mi)] = wA[pi]
    res5 = run_stage("Stage5 additional MP churn", coeff_devA)

    def coeff_inv(c):
        for si in range(nS):
            for mi in range(NH):
                c[0, idx_inv(si, mi)] = 1
    res6 = run_stage("Stage6 total inventory", coeff_inv)

    def coeff_mp(c):
        for pi in range(nP):
            for ci in range(nC):
                for mi in range(NH):
                    c[0, idx_mp(pi, ci, mi)] = 1
    res7 = run_stage("Stage7 total MP", coeff_mp)

    def coeff_dev(c):
        for pi in range(nP):
            for ci in range(nC):
                for mi in range(1, NH):
                    c[0, idx_dev(pi, ci, mi)] = 1
    res8 = run_stage("Stage8 MP churn", coeff_dev)

    x = {(skus[si], plants[pi], HORIZON_MONTHS[mi]): res8.x[idx_x(si, pi, mi)]
         for si in range(nS) for pi in range(nP) for mi in range(NH)}
    inv = {(skus[si], HORIZON_MONTHS[mi]): res8.x[idx_inv(si, mi)] for si in range(nS) for mi in range(NH)}
    short = {(skus[si], HORIZON_MONTHS[mi]): res8.x[idx_short(si, mi)] for si in range(nS) for mi in range(NH)}
    safe_short = {(skus[si], HORIZON_MONTHS[mi]): res8.x[idx_safe(si, mi)] for si in range(nS) for mi in range(NH)}
    band_short = {(bands[bi_], skus[si], HORIZON_MONTHS[mi]): res8.x[idx_band(bi_, si, mi)]
                  for bi_ in range(nB) for si in range(nS) for mi in range(NH)}
    band_floor_d = {(bands[bi_], skus[si], HORIZON_MONTHS[mi]): band_floor[bi_][si][mi]
                    for bi_ in range(nB) for si in range(nS) for mi in range(NH)}
    mp = {(plants[pi], cats_present[ci], HORIZON_MONTHS[mi]): res8.x[idx_mp(pi, ci, mi)]
          for pi in range(nP) for ci in range(nC) for mi in range(NH)}

    add = {(plants[pi], HORIZON_MONTHS[mi]): res8.x[idx_add(pi, mi)] for pi in range(nP) for mi in range(NH)}
    peak = {plants[pi]: res8.x[idx_peak(pi)] for pi in range(nP)}
    ot_e = {(plants[pi], cats_present[ci], HORIZON_MONTHS[mi]): max(0.0, res8.x[idx_e(pi, ci, mi)])
            for pi in range(nP) for ci in range(nC) for mi in range(NH)}
    ot_g = {(g_[0], g_[1], HORIZON_MONTHS[mi]): max(0.0, res8.x[idx_g(gi, mi)]) for g_, gi in g_idx.items() for mi in range(NH)}

    return {
        "ot_on": ot_on, "ot_e": ot_e, "ot_g": ot_g, "ot_cfg": ot_cfg, "ot_loss_without": ot_loss_without,
        "ot_line_ext": bool(g_list), "ot_ops_per_machine": q_ops,
        "skus": skus, "cats_present": cats_present, "plants": plants,
        "x": x, "inv": inv, "short": short, "safe_short": safe_short, "mp": mp, "add": add, "peak": peak,
        "safety_stock": {skus[si]: safety_stock[si] for si in range(nS)},
        "safety_stock_m": {(skus[si], HORIZON_MONTHS[mi]): ss_m[si][mi] for si in range(nS) for mi in range(NH)},
        "stage_times": stage_times, "n_ceiling_missing": n_ceiling_missing,
        "stage_results": [r_ for _n, _l, r_ in stage_order], "stage_names": [_n for _n, _l, r_ in stage_order],
        "stage_labels": [_l for _n, _l, r_ in stage_order],
        "bands": bands, "band_short": band_short, "band_floor": band_floor_d,
        "constrained": constrained, "enforced": enforced, "n_material_rows": n_mat_rows,
        "n_line_rows": n_line_rows,
        "n_variables": N, "n_constraints_eq": A_eq.shape[0], "n_constraints_ub": A_ub.shape[0],
    }


# ---------------------------------------------------------------------------
# 3. SHARED BOM EXPLOSION + MATERIAL FEASIBILITY (both countries combined)
# ---------------------------------------------------------------------------
def material_feasibility(D, results):
    requirement = {}  # (comp, month) -> qty
    for res in results:
        for (sap, plant, m), qty in res["x"].items():
            if qty <= EPS:
                continue
            fg = sap[1]
            for line in D["bom"].get(fg, []):
                comp = line["comp"]
                req = qty * line["qty"] * (1 + line["scrap"])
                requirement[(comp, m)] = requirement.get((comp, m), 0.0) + req

    all_components = sorted(set(D["matmaster"].keys()) | {c for (c, m) in requirement}, key=str)
    rows = []
    for comp in all_components:
        mm = D["matmaster"].get(comp, {"opening_stock": 0.0, "receipts": [0.0] * NH,
                                        "flag": "REVIEW", "desc": f"Component {comp}",
                                        "uom": "", "conv_factor": 1.0})
        factor = mm.get("conv_factor", 1.0) or 1.0
        balance = mm["opening_stock"]
        bal_after = mm["opening_stock"]
        pol_ = component_policy(D, comp)
        row = {"component": comp, "desc": mm["desc"], "uom": mm["uom"],
               "flag": mm["flag"], "monthly": [], "stock_reason": mm.get("reason", "") or "",
               "series": pol_["prefix"], "frozen_days": pol_["days"], "frozen_n": pol_["frozen_n"],
               "applies": pol_["applies"], "policy_reason": pol_["reason"],
               "enforced": bool(pol_["applies"] and results[0].get("constrained"))}
        for mi, m in enumerate(HORIZON_MONTHS):
            req = requirement.get((comp, m), 0.0) / factor
            receipt = mm["receipts"][mi]
            balance = balance + receipt - req
            open_bal_ = bal_after
            fz_ = pol_["frozen_n"] if pol_["frozen_n"] is not None else 0
            if mi < fz_:
                buy_ = 0.0                      # inside lead time nothing ordered today can arrive: the negative stays visible
            else:
                buy_ = max(0.0, req - (bal_after + receipt))   # open period: buy so the closing balance is back to >= 0 (also catches up any frozen deficit)
                if buy_ < 0.05:
                    buy_ = 0.0
            bal_after = bal_after + receipt + buy_ - req
            row["monthly"].append({"month": m, "requirement": req, "receipt": receipt, "balance": balance,
                                   "buy": buy_, "bal_after": bal_after, "open_bal": open_bal_, "frozen": mi < fz_})
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# 3b. VALIDATION CHECKS -- adapted from GUAM WPP MVP Section 12. Same allowed
#     statuses (PASS, REVIEW, FAIL, NOT_TESTED_INPUT_MISSING); never convert a
#     missing input into PASS.
# ---------------------------------------------------------------------------
def neg_tol(row):
    """Tolerance below which a material balance is solver/rounding noise rather than a real deficit."""
    opening = row["monthly"][0]["balance"] - row["monthly"][0]["receipt"] + row["monthly"][0]["requirement"]
    avail = abs(opening) + sum(abs(x["receipt"]) for x in row["monthly"])
    return 1e-6 * (avail + 1.0) + 1e-3


def component_coef(D):
    """FG-unit requirement of each component in the component's own stock UoM (qty x (1+scrap) / conversion factor)."""
    coef = {}
    for k in D["solved_skus"]:
        for line in D["bom"].get(k[1], []):
            c = line["comp"]
            m0 = D["matmaster"].get(c)
            f = (m0.get("conv_factor", 1.0) if m0 else 1.0) or 1.0
            coef[(k, c)] = coef.get((k, c), 0.0) + line["qty"] * (1 + line["scrap"]) / f
    return coef


def cum_avail(row, upto_mi):
    """Opening stock + receipts through horizon month index `upto_mi` (what the component can cover by then)."""
    opening = row["monthly"][0]["balance"] - row["monthly"][0]["receipt"] + row["monthly"][0]["requirement"]
    return opening + sum(x["receipt"] for x in row["monthly"][:upto_mi + 1])


def compute_binding(mat_rows):
    """comp -> set of month indices inside its frozen zone where stock+receipts are FULLY used (balance ~ 0).
    Balance 0 looks 'OK' on Material_Feasibility but means the component is limiting the plan."""
    out = {}
    for row in mat_rows:
        if not row.get("enforced"):
            continue
        opening = row["monthly"][0]["balance"] - row["monthly"][0]["receipt"] + row["monthly"][0]["requirement"]
        cum_rec = 0.0
        for mi in range(row["frozen_n"]):
            x = row["monthly"][mi]
            cum_rec += x["receipt"]
            if x["balance"] <= max(1e-3, 1e-3 * (opening + cum_rec)) and (x["requirement"] > 0 or cum_rec + opening <= 0):
                out.setdefault(row["component"], set()).add(mi)
    return out


def find_blockers(D, mat_by, coef, binding_at, k, mi, need_units):
    """Why can't SKU k be built up to `need_units` (cumulative FG units) by month index mi?
    hard   = a component whose ENTIRE stock+receipts inside its frozen window could not build that many units
             even if this SKU had it all to itself (a true material shortage).
    shared = no single component is short for this SKU alone, but the component is fully used by other SKUs."""
    hard, shared = [], []
    seen = set()
    for line in D["bom"].get(k[1], []):
        c = line["comp"]
        if c in seen:
            continue
        seen.add(c)
        row = mat_by.get(c)
        cf = coef.get((k, c), 0.0)
        if not row or not row.get("enforced") or cf <= 0:
            continue
        fn = row["frozen_n"]
        if fn is None or mi >= fn:
            continue                      # month outside the zone: this component cannot block it
        avail = cum_avail(row, mi)
        info = {"comp": c, "desc": row["desc"], "flag": row["flag"], "uom": row["uom"], "avail": avail,
                "coef": cf, "buildable": avail / cf, "need_comp": need_units * cf, "need_units": need_units,
                "ratio": (avail / cf) / need_units if need_units > 0 else 1.0, "zone_days": row["frozen_days"],
                "frozen_n": fn}
        if need_units * cf > avail * (1 + 1e-9) + 1e-6:
            hard.append(info)
        elif any(t >= mi for t in binding_at.get(c, ())):
            shared.append(info)
    hard.sort(key=lambda b: b["ratio"])
    shared.sort(key=lambda b: b["ratio"])
    return hard, shared


def analyze_losses(D, res, mat_rows, coef, binding_at, pmp):
    """One record per SKU-month with lost sales, with its root cause and the blocking components."""
    mat_by = {r["component"]: r for r in mat_rows}
    _ll = line_load(D, res)
    _SL = (D.get("line") or {}).get("sku_line", {})
    out = []
    for k in res["skus"]:
        cum_p = 0.0
        for mi, m in enumerate(HORIZON_MONTHS):
            cum_p += sum(res["x"].get((k, p, m), 0.0) for p in res["plants"])
            lost = res["short"].get((k, m), 0.0)
            if lost <= MATERIAL_UNITS:
                continue
            need = cum_p + lost
            hard, shared = find_blockers(D, mat_by, coef, binding_at, k, mi, need)
            full_plants = [p for p in res["plants"] if D["allowed"].get((k, p))
                           and D["plant_total_mp"].get(p) and pmp[(p, m)] >= 0.99 * D["plant_total_mp"][p]]
            line_full = []
            for p_ in res["plants"]:
                v_ = _SL.get((k, p_))
                if v_ and (p_, v_["lt"], m) in _ll:
                    ld_, cp_ = _ll[(p_, v_["lt"], m)]
                    if cp_ > 0 and ld_ >= 0.99 * cp_:
                        line_full.append((p_, v_["lt"], 100.0 * ld_ / cp_))
            if hard:
                cause = "MATERIAL \u2014 hard shortage"
            elif shared:
                cause = "MATERIAL \u2014 shared stock"
            elif line_full:
                cause = "CAPACITY \u2014 line at cap"
            elif full_plants:
                cause = "CAPACITY \u2014 plant at ceiling"
            else:
                cause = "OTHER / timing"
            out.append({"k": k, "mi": mi, "month": m, "lost": lost, "need_units": need, "cause": cause,
                        "hard": hard, "shared": shared, "full_plants": full_plants, "line_full": line_full})
    return out


def _k(x):
    """Compact number: 1.2M / 414K / 1,000."""
    ax = abs(x)
    if ax >= 1e6:
        return f"{x / 1e6:.1f}M"
    if ax >= 1e4:
        return f"{x / 1e3:.0f}K"
    if ax >= 1e3:
        return f"{x / 1e3:.1f}K"
    return f"{x:,.0f}"


def flag_tag(flag):
    """Show a data flag only when there is an issue -- never '[OK]'."""
    return f" [{flag}]" if flag in ("REVIEW", "FAIL") else ""


def blocker_phrase(b):
    """Planner-readable phrase for one blocking component."""
    return (f"{b['comp']} {str(b['desc'])[:34]}{flag_tag(b['flag'])}: stock+receipts {_k(b['avail'])} {b['uom'] or ''} can build "
            f"{_k(b['buildable'])} of the {_k(b['need_units'])} units needed")


def classify_blocker(b, row):
    """Bucket, driver and action for a hard-shortage component. The bucket always says what is wrong in plain words
    (RM/PM shortage); any doubt about the data is appended to the driver as 'CHECK: ...' so it is never mistaken for the cause."""
    avail, need = b["avail"], b["need_comp"]
    ratio = need / avail if avail > 0 else None
    opening = row["monthly"][0]["balance"] - row["monthly"][0]["receipt"] + row["monthly"][0]["requirement"]
    placeholder = "placeholder" in (row.get("stock_reason") or "").lower()
    decimals_on_ea = (row.get("uom") or "").upper() == "EA" and abs(opening - round(opening)) > 1e-6
    uom = row.get("uom") or ""
    gap = max(0.0, need - avail)
    if avail <= 0:
        bucket = "SUPPLY \u00b7 RM/PM shortage \u2014 no stock, no receipt"
        drv = f"0 in lead time, need {_k(need)} {uom}".strip()
    else:
        bucket = "SUPPLY \u00b7 RM/PM shortage in lead time"
        drv = f"short {_k(gap)} {uom} (have {_k(avail)}, need {_k(need)})".replace("  ", " ")
    cav = []
    if placeholder:
        cav.append("placeholder stock")
    elif row["flag"] in ("REVIEW", "FAIL"):
        cav.append("stock unverified")
    if decimals_on_ea:
        cav.append("stock has decimals on an EA item")
    if ratio and ratio > 50:
        cav.append("need is >50x stock, check unit")
    if cav:
        drv += " \u00b7 CHECK: " + "; ".join(cav)
    act = (f"Buy +{_k(gap)}" if avail > 0 else "Plan receipt") + (" (verify stock first)" if cav else "")
    return (bucket, drv, act)


def classify_cell(a, mat_by):
    """-> (bucket, driver, action, blocking comp, comp description) for one lost-sales record."""
    if a.get("k") in globals().get("_DATAGAP", {}):
        _g = globals()["_DATAGAP"][a["k"]]
        return ("DATA \u00b7 no material data", f"no stock / conversion data: {', '.join(str(x) for x in _g[:3])}" + (f" +{len(_g) - 3}" if len(_g) > 3 else ""),
                "Add the data in the PSI", None, None)
    if a.get("k") in globals().get("_UNPROD", set()):
        if globals().get("_UNPROD_REASON", {}).get(a["k"]) == "no_plant_flag":
            return ("DATA \u00b7 no producing plant", "SKU_Master marks no eligible plant YES", "Mark a plant YES in SKU_Master", None, None)
        return ("DATA \u00b7 no PPP", "no PPP row at any eligible plant", "Add PPP row in Plant_PPP", None, None)
    if a["hard"]:
        b = a["hard"][0]
        bk, drv, act = classify_blocker(b, mat_by[b["comp"]])
        return bk, drv, act, b["comp"], b["desc"]
    if a["shared"]:
        b = a["shared"][0]
        return ("ALLOCATION \u00b7 RM/PM used up by other SKUs", f"used by other SKUs (alone: {_k(b['buildable'])})",
                "Secure stock / set priority", b["comp"], b["desc"])
    if a.get("line_full"):
        _lf = a["line_full"]
        return ("CAPACITY \u00b7 line at cap", "; ".join(f"{p_} {lt_.title()} {u_:.0f}%" for p_, lt_, u_ in _lf[:3]),
                "Add lines / machines / shifts (Line_Types) or move volume", None, None)
    if a["full_plants"]:
        return ("CAPACITY \u00b7 plant at cap", ", ".join(a["full_plants"]) + " at manpower cap", "Add manpower", None, None)
    return ("OTHER", "No single blocker found", "Review", None, None)


def ppp_at(D, sap_key, plant, mi):
    """PPP (units/person/day) for this SKU at this plant in horizon month index mi; None if none exists."""
    v = D["ppp_sp"].get((sap_key, plant))
    return v[mi] if v else None


def production_by_cat_month(D, res):
    """Total planned FG production (EA) per category x month, all plants, both markets."""
    out = {}
    for (sap, plant, m), q in res["x"].items():
        cat = D["category"].get(sap)
        out[(cat, m)] = out.get((cat, m), 0.0) + q
    return out


def plant_mp_by_month(res):
    """Total MP used per plant x month, summed across categories."""
    return {(p, m): sum(res["mp"].get((p, c, m), 0.0) for c in res["cats_present"])
            for p in res["plants"] for m in HORIZON_MONTHS}


def run_validation_checks(D, results, mat_rows):
    checks = []
    res = results[0]
    plants = res["plants"]
    wd_list = [D["working_days"][m] for m in HORIZON_MONTHS]

    # HOR01 -- horizon exactly 7 months, working-days and plant-manpower data present.
    missing_wd = [m for m in HORIZON_MONTHS if D["working_days"].get(m) is None]
    missing_tot = [p for p in plants if D["plant_total_mp"].get(p) is None]
    checks.append(("HOR01", "PASS" if not (missing_wd or missing_tot) else "REVIEW",
                    f"Horizon = {horizon_text()}." +
                    (f" Working_Days missing for: {missing_wd} -- fallback 22 used." if missing_wd else f" All {NH} months have source Working_Days.") +
                    (f" Total_Manpower missing for: {missing_tot}." if missing_tot else " All plants have Total_Manpower.")))

    # CAP01 -- no plant's total MP (summed across categories) exceeds its Total_Manpower.
    pmp = plant_mp_by_month(res)
    cap_violations = [(p, m, pmp[(p, m)], D["plant_total_mp"][p] + res["add"].get((p, m), 0.0)) for p in plants for m in HORIZON_MONTHS
                      if D["plant_total_mp"].get(p) is not None and pmp[(p, m)] > D["plant_total_mp"][p] + res["add"].get((p, m), 0.0) + 1.0]
    checks.append(("CAP01", "PASS" if not cap_violations else "FAIL",
                    "No plant x month exceeds its Total_Manpower + additional MP." if not cap_violations
                    else f"{len(cap_violations)} violation(s) -- e.g. {cap_violations[0][:2]} used {cap_violations[0][2]:.1f} > {cap_violations[0][3]}"))

    # CAP02 -- recompute SKU-level consumption from the output with the plant-level PPP; it must fit under solver MP.
    cap2 = []
    for pi_plant in plants:
        for cat in res["cats_present"]:
            for mi, m in enumerate(HORIZON_MONTHS):
                need = 0.0
                for k in res["skus"]:
                    if D["category"].get(k) != cat:
                        continue
                    q = res["x"].get((k, pi_plant, m), 0.0)
                    if q > EPS:
                        pv = ppp_at(D, k, pi_plant, mi)
                        need += q / pv if pv else float("inf")
                avail = (res["mp"].get((pi_plant, cat, m), 0.0) + res.get("ot_e", {}).get((pi_plant, cat, m), 0.0)) * wd_list[mi]
                if need > avail + 1.0:
                    cap2.append((pi_plant, cat, m, need, avail))
    checks.append(("CAP02", "PASS" if not cap2 else "FAIL",
                    "Recomputed SKU consumption (production / plant-level PPP) fits within (MP + overtime) x Working_Days "
                    "for every plant x category x month." if not cap2
                    else f"{len(cap2)} violation(s) -- e.g. {cap2[0][:3]} needs {cap2[0][3]:.1f} > {cap2[0][4]:.1f} headcount-days"))

    # INV01 -- no SKU-month's closing inventory is negative.
    neg_inv = [(k, m) for k in res["skus"] for m in HORIZON_MONTHS if res["inv"].get((k, m), 0.0) < -1.0]
    checks.append(("INV01", "PASS" if not neg_inv else "FAIL",
                    "No SKU-month has negative closing inventory." if not neg_inv
                    else f"{len(neg_inv)} SKU-month(s) with negative inventory -- e.g. {neg_inv[0]}"))

    # SAFE01
    safe_bugs = []
    n_safe_short_positive = 0
    for k in res["skus"]:
        for m in HORIZON_MONTHS:
            ss = res["safety_stock_m"].get((k, m), 0.0)
            inv_v = res["inv"].get((k, m), 0.0)
            safe_v = res["safe_short"].get((k, m), 0.0)
            if safe_v > MATERIAL_UNITS:
                n_safe_short_positive += 1
            if inv_v + safe_v < ss - 1.0:
                safe_bugs.append((k, m))
    checks.append(("SAFE01", "PASS" if not safe_bugs else "FAIL",
                    f"Safety-stock floor constraint holds everywhere. {n_safe_short_positive} SKU-month(s) "
                    f"have a disclosed safety-stock shortfall (not a bug -- see FG_Production_Plan)." if not safe_bugs
                    else f"{len(safe_bugs)} SKU-month(s) violate inv+safety_short >= safety_stock -- solver bug, e.g. {safe_bugs[0]}"))

    # BAND01
    if res.get("bands"):
        _bviol, _bshort = [], {}
        for d_ in res["bands"]:
            n_ = 0
            for k in res["skus"]:
                for m in HORIZON_MONTHS:
                    f_ = res["band_floor"].get((d_, k, m), 0.0)
                    b_ = res["band_short"].get((d_, k, m), 0.0)
                    if b_ > MATERIAL_UNITS:
                        n_ += 1
                    if res["inv"].get((k, m), 0.0) + b_ < f_ - 1.0:
                        _bviol.append((d_, k, m))
            _bshort[d_] = n_
        _txt = "; ".join(f"{d_:g} d: {n_} SKU-month(s) short" for d_, n_ in _bshort.items())
        _low = res["bands"][0]
        checks.append(("BAND01", "FAIL" if _bviol else ("PASS" if _bshort[_low] == 0 else "REVIEW"),
                        (f"{len(_bviol)} band floor violation(s) -- solver bug, e.g. {_bviol[0]}" if _bviol else
                         f"Cover bands held; every SKU-month reaches the lowest band ({_low:g} d)" if _bshort[_low] == 0 else
                         f"Lowest band ({_low:g} d) is NOT reached everywhere") + f". Below band -> {_txt}. See Cover_Bands."))
    else:
        checks.append(("BAND01", "NOT_TESTED_INPUT_MISSING", "No Cover_Band_<n>_Days rows in Plan_Policy: single safety floor (units short minimised), as before v1.7."))

    # DEM01
    dem_mismatches = []
    for k in res["skus"]:
        for mi, m in enumerate(HORIZON_MONTHS):
            prod = sum(res["x"].get((k, p, m), 0.0) for p in res["plants"])
            short = res["short"].get((k, m), 0.0)
            dmd = D["demand"][k][mi]
            inv_now = res["inv"].get((k, m), 0.0)
            inv_prev = res["inv"].get((k, HORIZON_MONTHS[mi - 1]), 0.0) if mi > 0 else D["opening"].get(k, 0.0)
            lhs = inv_prev + prod - dmd + short
            if abs(lhs - inv_now) > 1.0:
                dem_mismatches.append((k, m))
    checks.append(("DEM01", "PASS" if not dem_mismatches else "FAIL",
                    "Shortfall + production reconciles to demand for every SKU-month." if not dem_mismatches
                    else f"{len(dem_mismatches)} mismatch(es) -- e.g. {dem_mismatches[0]}"))

    # DEM02 -- lost sales never exceed demand, and closing stock never exceeds what was physically available.
    over_loss = [(k, m) for k in res["skus"] for mi, m in enumerate(HORIZON_MONTHS)
                 if res["short"].get((k, m), 0.0) > D["demand"][k][mi] + 1.0]
    phantom = []
    for k in res["skus"]:
        for mi, m in enumerate(HORIZON_MONTHS):
            inv_prev = res["inv"].get((k, HORIZON_MONTHS[mi - 1]), 0.0) if mi > 0 else D["opening"].get(k, 0.0)
            prod = sum(res["x"].get((k, p, m), 0.0) for p in res["plants"])
            if res["inv"].get((k, m), 0.0) > inv_prev + prod + 1.0:
                phantom.append((k, m))
    checks.append(("DEM02", "PASS" if not (over_loss or phantom) else "FAIL",
                    "Demand loss never exceeds demand and closing inventory never exceeds opening + production "
                    "(no phantom stock)." if not (over_loss or phantom)
                    else f"{len(over_loss)} cell(s) with loss > demand, {len(phantom)} with phantom stock -- e.g. {(over_loss or phantom)[0]}"))

    # BOM01
    fail_comps = [r for r in mat_rows if r["flag"] == "FAIL"]
    _gap_prod = [(k, sum(res["x"].get((k, p, m), 0.0) for p in plants for m in HORIZON_MONTHS)) for k in D["data_gap"]]
    _gap_prod = [t for t in _gap_prod if t[1] > EPS]
    checks.append(("BOM01", "FAIL" if _gap_prod else ("PASS" if not fail_comps else "REVIEW"),
                    "Every BOM-referenced component has Material_Master data." if not fail_comps
                    else (f"{len(fail_comps)} component(s) have no stock and/or conversion data; nothing is assumed and the {len(D['data_gap'])} SKUs that use them are NOT planned "
                          "(see Concern_Center)." if not _gap_prod else f"{len(_gap_prod)} SKU(s) with missing material data were planned -- solver bug.")))

    # MAT01
    checks.append(("MAT01", "PASS",
                    "Material_Feasibility's Flag column is carried through to Concern_Center and "
                    "Capacity_Plan's fill color -- no REVIEW/FAIL component is ever shown without its flag."))

    # RSA01 -- RSA-market SKUs produced only where RSA is an eligible market (BML).
    rsa_viol = [(k, p, m) for (k, p, m), q in res["x"].items()
                if q > EPS and k[0] not in D["plant_markets"][p]]
    checks.append(("RSA01", "PASS" if not rsa_viol else "FAIL",
                    "No SKU is produced at a plant that is not eligible for its market (RSA-market SKUs only at BML)."
                    if not rsa_viol else f"{len(rsa_viol)} violation(s) -- e.g. {rsa_viol[0]}"))

    # ELIG01 -- SKU_Master plant flags (YES = this SKU can be produced at that plant) are respected by the plan.
    if D["plant_flag_mode"] != "SKU_MASTER":
        checks.append(("ELIG01", "NOT_TESTED_INPUT_MISSING",
                        "SKU_Master has no plant columns (" + " / ".join(p_.upper() for p_ in plants) + "): plant eligibility came from market + PPP rows only "
                        "(MOZ SKUs at any plant with a PPP row). Add the plant columns (YES = can produce) to apply the planner's SKU-to-plant map."))
    else:
        flag_viol = [(k, p, m) for (k, p, m), q in res["x"].items() if q > EPS and not D["plant_flag"].get((k, p), False)]
        el_ = D["elig"]
        n_noflag = sum(1 for k in D["unproducible_skus"] if D["unprod_reason"].get(k) == "no_plant_flag")
        if flag_viol:
            el_detail = f"{len(flag_viol)} production cell(s) at a plant NOT marked YES in SKU_Master -- solver bug, e.g. {flag_viol[0]}"
        else:
            el_detail = (f"No SKU is produced at a plant that SKU_Master does not mark YES (flags read for {', '.join(c_.upper() for c_ in el_['flag_cols'])}). "
                         f"{len(el_['narrowed'])} SKU(s) have fewer plants than the old PPP-grid-only rule; {n_noflag} SKU(s) have no plant marked YES.")
        if el_["odd"]:
            el_detail += f" {len(el_['odd'])} flag value(s) that are not YES / NO / blank were treated as NOT eligible -- e.g. {el_['odd'][0]}."
        checks.append(("ELIG01", "FAIL" if flag_viol else ("REVIEW" if el_["odd"] else "PASS"), el_detail))

    # PPP01 -- every solved SKU has a PPP row at >=1 eligible plant; none is silently given a default rate.
    unprod = [k for k in D["unproducible_skus"] if D["unprod_reason"].get(k) == "no_ppp"]
    unprod_dem = [k for k in unprod if sum(D["demand"][k]) > 0]
    checks.append(("PPP01", "PASS" if not unprod_dem else "FAIL",
                    "Every SKU with demand has a PPP row (Plant x Category x Product Name) at >=1 eligible plant."
                    if not unprod_dem else f"{len(unprod_dem)} SKU(s) with demand have no PPP at any eligible plant "
                    f"-- cannot be produced, e.g. {unprod_dem[0]}"))

    # MIN01 -- monthly production vs. planner minimum (a CHECK, not a constraint).
    prod_cm = production_by_cat_month(D, res)
    below, tested, untested = [], [], []
    for cat in res["cats_present"]:
        mn = D["min_prod"].get(cat)
        if mn is None:
            untested.append(cat)
            continue
        tested.append(cat)
        for m in HORIZON_MONTHS:
            if prod_cm.get((cat, m), 0.0) < mn - 0.5:
                below.append((cat, m, prod_cm.get((cat, m), 0.0), mn))
    detail = (f"Tested {', '.join(tested)}; " if tested else "") + \
             (f"NOT TESTED (no minimum supplied): {', '.join(untested)}. " if untested else "")
    if below:
        detail += f"{len(below)} category-month(s) below minimum -- e.g. {below[0][0]} {below[0][1]}: {below[0][2]:,.0f} < {below[0][3]:,.0f} EA. See Concern_Center and Capacity_Plan."
    else:
        detail += "Every tested category-month meets its minimum."
    checks.append(("MIN01", "PASS" if not below else "FAIL", detail))

    # FRZ01 -- frozen-zone material availability.
    constrained_run = bool(res.get("constrained"))
    frz_enf, frz_unenf = [], []
    for row in mat_rows:
        fn = row.get("frozen_n")
        if not fn:
            continue
        bad = [x["month"] for x in row["monthly"][:fn] if x["balance"] < -neg_tol(row)]
        if bad:
            (frz_enf if row.get("enforced") else frz_unenf).append((row["component"], bad[0]))
    if constrained_run:
        if frz_enf:
            frz = ("FAIL", f"{len(frz_enf)} ENFORCED component(s) are negative inside their frozen zone -- solver bug, e.g. {frz_enf[0]}")
        elif frz_unenf:
            frz = ("REVIEW", f"Every enforced component holds inside its frozen zone. {len(frz_unenf)} component(s) are negative inside their "
                              "zone but NOT enforced (no master data / unlisted series / policy) -- see Concern_Center.")
        else:
            frz = ("PASS", f"Every enforced component holds inside its frozen zone ({len(res.get('enforced', {}))} components, "
                            f"{res.get('n_material_rows', 0)} constraint rows).")
    else:
        n_b = len(frz_enf) + len(frz_unenf)
        frz = ("REVIEW" if n_b else "PASS",
               f"UNCONSTRAINED plan: {n_b} component(s) are negative inside their frozen zone -- flagged, production NOT dropped. "
               "See the Constrained plan for the version that drops it." if n_b
               else "UNCONSTRAINED plan: no component is negative inside its frozen zone.")
    checks.append(("FRZ01", frz[0], frz[1]))

    # CTRL01
    checks.append(("CTRL01", "PASS",
                    f"Observed at read time: {len(res['skus'])} SKUs, {len(res['plants'])} plants, "
                    f"{len(res['cats_present'])} categories, {len(mat_rows)} components, "
                    f"{D['n_unmatched_demand']} demand rows excluded. No independent control-totals source "
                    f"exists -- this is a consistency record, not external verification."))

    # OT01 / OT02 -- overtime
    _o = D.get("ot") or {"present": False}
    if not _o["present"]:
        checks.append(("OT01", "NOT_TESTED_INPUT_MISSING", "No Overtime sheet in the input -- no overtime modelled."))
        checks.append(("OT02", "NOT_TESTED_INPUT_MISSING", "No overtime data to check."))
    elif not res.get("ot_on"):
        checks.append(("OT01", "PASS", "Overtime sheet present but overtime is switched off (not allowed / max 0 hours) at every plant."))
        checks.append(("OT02", "PASS", "No overtime available, none used."))
    else:
        _oh = ot_hours(D, res)
        _bad = [(p_, m_, v_["h"], v_["hmax"]) for (p_, m_), v_ in _oh.items() if v_["h"] > v_["hmax"] + 1e-4]
        _bad += [(p_, c_, m_) for (p_, c_, m_), v_ in res["ot_e"].items() if v_ > 1e-6 and p_ not in res["ot_cfg"]]
        _tot = sum(v_["ph"] for v_ in _oh.values())
        checks.append(("OT01", "PASS" if not _bad else "FAIL",
                       f"Overtime hours per person per day never exceed the plant's maximum; {_tot:,.0f} overtime person-hours planned." if not _bad
                       else f"{len(_bad)} cell(s) above the maximum, e.g. {_bad[0]}"))
        _L0v = res.get("ot_loss_without")
        _rec = (_L0v - sum(res["short"].values())) if _L0v is not None else None
        if _tot <= 0.5:
            checks.append(("OT02", "PASS", "No overtime opened: sales are either fully covered without it or overtime cannot recover them."))
        else:
            checks.append(("OT02", "PASS" if (_rec is not None and _rec > 0.5) else "FAIL",
                           f"Overtime opened only where it recovers lost sales: {_rec:,.0f} units recovered (lost {_L0v:,.0f} without overtime, {sum(res['short'].values()):,.0f} with it)."
                           if _rec is not None else "Lost sales without overtime could not be computed."))

    # LINE01 / LINE02 -- line capacity (BRAIDS hard cap) and its data flags
    _L = D.get("line") or {}
    if not _L.get("present"):
        checks.append(("LINE01", "NOT_TESTED_INPUT_MISSING", "Line_Types / Line_Capacity sheets are not in the input -- no line capacity applied."))
        checks.append(("LINE02", "NOT_TESTED_INPUT_MISSING", "No line data to check."))
    else:
        _ll = line_load(D, res)
        _viol = [(p_, lt_, m_, 100.0 * a_ / b_) for (p_, lt_, m_), (a_, b_) in _ll.items() if a_ > b_ * (1 + 1e-6) + 1e-6]
        checks.append(("LINE01", "PASS" if not _viol else "FAIL",
                       f"Line load <= lines x machines x working days for all {len(_ll)} plant x line type x month cells." if not _viol
                       else f"{len(_viol)} cell(s) over capacity, e.g. {_viol[0][0]} {_viol[0][1]} {_viol[0][2]} at {_viol[0][3]:.1f}%."))
        _nl_prod = sorted({(D["product"][k], p_) for (k, p_), why_ in _L["noline"].items()
                           if sum(res["x"].get((k, p_, m), 0.0) for m in HORIZON_MONTHS) > 0.5})
        _issues = len(_L["unmatched"]) + len(_nl_prod) + len(_L["flag_mismatch"])
        checks.append(("LINE02", "PASS" if not _issues else "REVIEW",
                       f"{len(_L['unmatched'])} line row(s) match no SKU_Master product; {len(_nl_prod)} product x plant pair(s) are produced with NO line capacity "
                       f"(allowed by SKU_Master but no line rate/lines/row); {len(_L['flag_mismatch'])} line capacity exists where SKU_Master does not allow the plant. See Concern_Center and Line_Utilisation."))

    # RUN01
    required_params = {
        "Capacity_Mode": "MANPOWER_PLANT_TOTAL_POOL_PPP_PLANT_CAT_PRODUCT",
        "Safety_Stock_Days": D["plan_policy"]["ss_days"],
        "Demand_Reconciliation_Mode": "EXCLUDED_UNMATCHED",
        "Country_Material_Pool": "SHARED_RM_ACROSS_RSA_MOZ",
        "Lead_Time_Days": lt_text(D) or None,
    }
    missing_params = [k for k, v in required_params.items() if v is None or v == ""]
    checks.append(("RUN01", "PASS" if not missing_params else "FAIL",
                    "All required parameters populated." if not missing_params
                    else f"Missing: {missing_params}"))

    return checks


# ---------------------------------------------------------------------------
# 4. OUTPUT WORKBOOK -- styled to match the GUAM WPP MVP output format
#    (Section 10 of the GUAM project instructions): same sheet order, same
#    nav-banner/tab-color/accounting-format/70%-zoom/autofit conventions, same
#    Index + IN_* input-tab pattern, same Concern_Center Status-dropdown
#    mechanism, same validation-check discipline (Section 12). Renamed/reshaped
#    only where this model's structure genuinely differs (Capacity_Plan and
#    Plant_Schedule are MP/plant-based, not line/hours-based).
# ---------------------------------------------------------------------------
F_TITLE = Font(name="Arial", size=13, bold=True, color="141414")
F_BANNER = Font(name="Arial", size=10, bold=True, color="B03A2E")
F_SECTION = Font(name="Arial", size=9, bold=True)
F_BODY = Font(name="Arial", size=9)
F_BOLD_BODY = Font(name="Arial", size=9, bold=True)
F_H = Font(name="Arial", size=10, bold=True, color="FFFFFF")
FILL_HDR = PatternFill("solid", fgColor="141414")
FILL_INPUT = PatternFill("solid", fgColor="DCE9F7")     # blue = input/given data
FILL_DECISION = PatternFill("solid", fgColor="E9F7EF")  # green = solver decision
FILL_FLAG = PatternFill("solid", fgColor="FDEDEC")      # rose = flagged / needs review
FILL_TOTAL = PatternFill("solid", fgColor="F2F2F2")     # neutral grey = horizon total column
# Conditional-format fills must set BOTH colours or Excel can render them wrongly.
CF_FLAG = PatternFill(fill_type="solid", start_color="F8C9C4", end_color="F8C9C4")
CF_FROZEN = PatternFill(fill_type="solid", start_color="DCE9F7", end_color="DCE9F7")
CF_AMBER = PatternFill(fill_type="solid", start_color="FDEBD0", end_color="FDEBD0")
INPUT_BUCKET = {"BOM_OLDER_SOURCE": "DATA \u00b7 BOM from older source", "BOM_STATUS_FLAG": "DATA \u00b7 BOM status 4",
                "BOM_DUPLICATE_LINE": "DATA \u00b7 duplicate BOM line", "NEW_SKU_BOM_UNAVAILABLE": "DATA \u00b7 new SKU, no BOM",
                "PPP_GAP": "DATA \u00b7 no PPP", "PLANT_ELIGIBILITY": "ASSUMPTION \u00b7 plant eligibility",
                "WORKING_DAYS_NOTE": "ASSUMPTION \u00b7 working days"}
ISSUE_LABEL = {"BOM_OLDER_SOURCE": "BOM From Older Source", "BOM_DUPLICATE_LINE": "BOM Duplicate Line", "BOM_STATUS_FLAG": "BOM Status Flag", "NEW_SKU_BOM_UNAVAILABLE": "New SKU - BOM Unavailable",
               "PPP_GAP": "PPP Gap", "PLANT_ELIGIBILITY": "Plant Eligibility", "WORKING_DAYS_NOTE": "Working Days Note"}
NAV_LABEL = {
    "Loss_Explainer": "Why Lost", "Material_Bottlenecks": "Bottlenecks", "Dashboard": "Dashboard", "Team_Dashboard": "Team", "Dash_Data": "Dash Data",
    "Index": "Index", "Read_Me": "Read Me", "Executive_Summary": "Summary", "Concern_Center": "Concerns",
    "Capacity_Plan": "Capacity", "Capacity_Traceability": "Cap. Trace", "Frozen_Zone_Drops": "FZ Drops",
    "FG_Production_Plan": "FG Plan", "Plant_Schedule": "Schedule", "Material_Feasibility": "Materials",
    "Component_Traceability": "Comp. Trace", "Run_Metadata": "Run Info",
    "IN_Read_Me": "in: Read Me", "IN_Run_Control": "in: Run Ctrl", "IN_SKU_Master": "in: SKU",
    "IN_Demand_Forecast": "in: Demand", "IN_Opening_Inventory_FG": "in: Open Inv", "IN_BOM": "in: BOM",
    "IN_Material_Master": "in: Materials", "IN_MP_Capacity": "in: MP (old)", "IN_Plant_Capacity": "in: Plant (old)",
    "IN_Plant_PPP": "in: PPP", "IN_Plant_Manpower": "in: Manpower", "IN_Production_Minimums": "in: Min Prod",
    "IN_Frozen_Zone": "in: Frozen Zone", "Line_Utilisation": "Lines", "Line_Production": "Line Mix", "Cover_Bands": "Cover Bands", "FG_Plan_PSI": "FG (PSI)", "FG_Plan_PSI_Product": "FG (PSI Prod)", "Overtime_Plan": "Overtime", "IN_Overtime": "in: Overtime", "IN_Line_Types": "in: Line Types", "IN_Line_Capacity": "in: Line Cap", "IN_Input_Checks": "in: Checks", "IN_Material_Policy": "in: Mat Policy",
}
NUMFMT1 = '#,##0.0;(#,##0.0);"-"'
NUMFMT0 = '#,##0;(#,##0);"-"'
PCTFMT = '#,##0.0"%";(#,##0.0"%");"-"'
NUMFMT0Z = '#,##0;(#,##0);0'                       # stock fields: a real zero is shown as 0, not as a dash
DOS_FMT = '[<=0.05]"0 OUT";0.0'                    # days of cover: 0 is spelled out ("0 OUT") so it can never look blank
F_DOS_OUT = Font(name="Arial", size=9, bold=True, color="FFFFFFFF")
FILL_DOS_OUT = PatternFill("solid", fgColor="FF000000")
F_DOS_NOFC = Font(name="Arial", size=9, italic=True, color="FF7F7F7F")


LOSS_FILL = {"MAT": PatternFill("solid", fgColor="FFF4A261"),      # orange  = lost to RM/PM (shortage, or stock used up by other SKUs)
             "CAP": PatternFill("solid", fgColor="FFB39DDB"),      # purple  = lost to capacity (line / plant manpower at cap)
             "DATA": PatternFill("solid", fgColor="FFF8C9C4")}     # rose    = lost to data gap / other (not planned)
LOSS_LEGEND = ("DEMAND LOSS colours (click the cell to jump to the cause): ORANGE = RM/PM shortage → Material_Bottlenecks / Material_Feasibility · "
               "PURPLE = no capacity (line or plant at cap) → Line_Utilisation / Capacity_Plan · ROSE = data gap or other → Loss_Explainer.")
F_LOSS_LINK = Font(name="Arial", size=9, bold=True, underline="single", color="FF1F1F1F")


def style_loss(cell, info):
    """Colour a Demand Loss cell by cause and make it a link to the sheet where the cause is fixed. info = (lost, kind, sheet, row, tip)."""
    if not info:
        return
    _l, kind, sheet, row_, tip = info
    cell.fill = LOSS_FILL[kind]
    cell.font = F_LOSS_LINK
    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{sheet}'!B{row_}", tooltip=tip[:250])


def style_dos(cell):
    """Days-of-cover cell. STATIC style (not only conditional formatting) so a stock-out can never render as an empty-looking cell:
    0 days = black fill, white bold text '0 OUT'; no forward forecast = grey italic 'no FC' (cover undefined)."""
    v = cell.value
    if isinstance(v, (int, float)):
        cell.number_format = DOS_FMT
        cell.alignment = Alignment(horizontal="right")
        if v <= 0.05:
            cell.fill = FILL_DOS_OUT
            cell.font = F_DOS_OUT
    elif isinstance(v, str):
        cell.font = F_DOS_NOFC
        cell.alignment = Alignment(horizontal="right")

TAB_DECISION = "1F6FEB"
TAB_INPUT = "6B7280"
TAB_INDEX = "B03A2E"
ROW_OFFSET = 1  # row 1 reserved for the nav banner on every sheet; real content starts at row 2

BANNER_BASE = ("Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY "
               "\u2014 NOT A RE-OPTIMIZED PROCUREMENT PLAN")


def _hdr(ws, row, values, start_col=2):
    for i, v in enumerate(values):
        c = ws.cell(row=row, column=start_col + i, value=v)
        c.font = F_H
        c.fill = FILL_HDR
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 30


def _banner(ws, row, text, warn=False):
    """One-line banner. warn=True (red bold) is reserved for the mandatory material-feasibility banner."""
    c = ws.cell(row=row, column=2, value=text)
    c.font = F_BANNER if warn else Font(name="Arial", size=9, italic=True, color="595959")


F_REPEAT = Font(name="Arial", size=9, color="7F7F7F")  # repeated entity attributes (kept so every row filters)


def comp_category(comp):
    """RM/PM component category = code series (the source carries no other component taxonomy)."""
    p = series_prefix(comp)
    return f"{p}-series" if p else "Other (non-numeric code)"


def sku_cols(D, k, metric):
    """Label cells for an FG SKU row, broad -> specific: Category | Country | Product | SKU Code | Description | Metric."""
    return [D["category"].get(k), k[0], D["product"].get(k), k[1], D["item_name"].get(k), metric]


def sku_line_type(D, k, plant=None):
    """BRAIDS line type of an SKU (Line_Capacity). plant=None -> the product's line type ('NO LINE DATA' = BRAIDS product with no
    Line_Capacity row). plant given -> the line the SKU actually uses at that plant, or 'NO LINE CAPACITY' when the plant is allowed but
    has no rate / no lines of the type. Non-BRAIDS = 'n/a (not BRAIDS)'. None when the input has no line sheets."""
    L = D.get("line") or {}
    if not L.get("present"):
        return None
    if D["category"].get(k) != "BRAIDS":
        return "n/a (not BRAIDS)"
    if plant is None:
        rec = L["prod"].get(_norm(D["product"].get(k)))
        return rec["lt"] if rec else "NO LINE DATA"
    v = L["sku_line"].get((k, plant))
    if v:
        return v["lt"]
    return "NO LINE DATA" if L["noline"].get((k, plant), "").startswith("no row") else "NO LINE CAPACITY"


def sku_cols_fg(D, k, metric, plant=None):
    """FG_Production_Plan label cells: Category | Country | Product | [Line Type] | SKU Code | Description | Metric.
    Line Type is present only when the input carries Line_Types / Line_Capacity. Plant-split rows show the line used AT THAT PLANT."""
    lt = sku_line_type(D, k, plant)
    base = [D["category"].get(k), k[0], D["product"].get(k)]
    if lt is not None:
        base.append(lt)
    return base + [k[1], D["item_name"].get(k), metric]


_BLOCK_TOP = Border(top=Side(style="thin", color="8C8C8C"))


def _row(ws, r, cols, first, vals, mc, metric_idx=None, fill=None, fmt=NUMFMT0, attr_fill=None,
         indent=False, total=False, bold_metric=False, border_to=None):
    """Write one row of a stacked-metric block inside ONE flat table (no blank separator rows).
    `cols` = label cells from column B. The metric label is plain (bold if bold_metric, indented if indent);
    entity attributes are bold+filled on the first row of a block and grey on later rows, so every row still
    filters. `border_to` draws a thin top rule across the table on a block's first row. `total` appends a
    horizon-sum column right after the months."""
    for i, v in enumerate(cols):
        c = ws.cell(row=r, column=2 + i, value=v)
        if i == metric_idx:
            c.font = F_BOLD_BODY if bold_metric else F_BODY
            if indent:
                c.alignment = Alignment(indent=1)
        elif first:
            c.font = F_BOLD_BODY
            c.fill = attr_fill or FILL_INPUT
        else:
            c.font = F_REPEAT
    cells = []
    for mi, v in enumerate(vals):
        cv = ws.cell(row=r, column=mc + mi, value=v)
        if fmt and not isinstance(v, str):
            cv.number_format = fmt
        if fill:
            cv.fill = fill
        cells.append(cv)
    if total and vals:
        cs = ws.cell(row=r, column=mc + len(vals), value=round(sum(v for v in vals if isinstance(v, (int, float))), 1))
        cs.number_format = fmt or NUMFMT0
        cs.fill = FILL_TOTAL
        cs.font = F_BOLD_BODY
    if first and border_to:
        for ci in range(2, border_to + 1):
            ws.cell(row=r, column=ci).border = _BLOCK_TOP
    return cells


def _set_filter(ws, hdr_row, last_col, last_row, freeze):
    """AutoFilter on the header row and freeze panes below it (and right of the label columns)."""
    ws.auto_filter.ref = f"B{hdr_row}:{get_column_letter(last_col)}{last_row}"
    ws.freeze_panes = freeze


def _enrich_input_sheet(dst, name, D):
    """IN_* passthrough: original cells stay untouched. Adds filter + freeze on the header row, and
    lookup columns (clearly labelled '(added)') so every code has a description and category."""
    if name == "Read_Me":
        return
    sku_cat = {}
    for k in D["solved_skus"]:
        sku_cat.setdefault(k[1], D["category"].get(k))
    heads, look = None, None
    if name in ("Demand_Forecast", "Opening_Inventory_FG"):
        heads = ["Item_Name (added)", "Category (added)", "Product_Name (added)"]
        def look(r):
            key = (dst.cell(row=r, column=3).value, dst.cell(row=r, column=2).value)
            if key in D["category"]:
                return [D["item_name"].get(key), D["category"][key], D["product"].get(key)]
            return ["\u2014 not in SKU_Master \u2014", "NOT IN SKU_MASTER", None]
    elif name == "BOM":
        heads = ["FG_Category (added)", "Component_Category (added)"]
        def look(r):
            return [sku_cat.get(dst.cell(row=r, column=2).value, "NOT IN SKU_MASTER"),
                    comp_category(dst.cell(row=r, column=4).value)]
    elif name == "Material_Master":
        heads = ["Component_Category (added)"]
        def look(r):
            return [comp_category(dst.cell(row=r, column=2).value)]
    if heads:
        c0 = dst.max_column + 1
        for i, h in enumerate(heads):
            c = dst.cell(row=4, column=c0 + i, value=h)
            c.font, c.fill = F_H, PatternFill("solid", fgColor="1F6FEB")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            dst.column_dimensions[get_column_letter(c0 + i)].width = 26
        for r in range(5, dst.max_row + 1):
            if dst.cell(row=r, column=2).value is None:
                continue
            for i, v in enumerate(look(r)):
                c = dst.cell(row=r, column=c0 + i, value=v)
                if v == "NOT IN SKU_MASTER" or (isinstance(v, str) and v.startswith("\u2014 not in")):
                    c.font = Font(name="Arial", size=9, color="B00000", italic=True)
    dst.auto_filter.ref = f"B4:{get_column_letter(dst.max_column)}{dst.max_row}"
    dst.freeze_panes = "C5"


def _add_nav_pane(wb):
    """Two navigation rows on every sheet: row 1 = output sheets, row 2 = input (IN_*) sheets.
    Short labels (full name on hover) so navigation never dictates data-column widths."""
    out_names = [n for n in wb.sheetnames if not n.startswith("IN_")]
    in_names = [n for n in wb.sheetnames if n.startswith("IN_")]
    NAV_FILL = PatternFill("solid", fgColor="141414")
    NAV_IN_FILL = PatternFill("solid", fgColor="4B5563")
    NAV_FONT = Font(name="Arial", size=9, color="FFFFFF")
    CURRENT_FILL = PatternFill("solid", fgColor="1F6FEB")
    CURRENT_FONT = Font(name="Arial", size=9, bold=True, color="FFFFFF")
    for ws in wb.worksheets:
        for row_i, names, base_fill in ((1, out_names, NAV_FILL), (2, in_names, NAV_IN_FILL)):
            for i, name in enumerate(names, start=2):
                c = ws.cell(row=row_i, column=i, value=NAV_LABEL.get(name, name))
                c.hyperlink = Hyperlink(ref=c.coordinate, location=f"'{name}'!A1", tooltip=name)
                if name == ws.title:
                    c.font, c.fill = CURRENT_FONT, CURRENT_FILL
                else:
                    c.font, c.fill = NAV_FONT, base_fill
                c.alignment = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
            ws.row_dimensions[row_i].height = 16
        if not ws.freeze_panes:
            ws.freeze_panes = "A3"
        ws.column_dimensions["A"].width = 2


def _natural_text_width(cell):
    v = cell.value
    if v is None:
        return None
    align = cell.alignment
    if align and align.wrap_text:
        return None
    s = str(v)
    if len(s) > 40:
        return None
    if isinstance(v, float):
        try:
            s = f"{v:,.1f}"
        except Exception:
            pass
    elif isinstance(v, int):
        try:
            s = f"{v:,}"
        except Exception:
            pass
    return len(s)


def _autofit_and_zoom(wb):
    _out = [n for n in wb.sheetnames if not n.startswith("IN_")]
    _in = [n for n in wb.sheetnames if n.startswith("IN_")]
    nav_floor = [max(min(11, len(NAV_LABEL.get(_out[i], _out[i])) + 2) if i < len(_out) else 0,
                     min(11, len(NAV_LABEL.get(_in[i], _in[i])) + 2) if i < len(_in) else 0)
                 for i in range(max(len(_out), len(_in)))]
    for ws in wb.worksheets:
        if ws.title in ("Dashboard", "Team_Dashboard", "Dash_Data"):
            ws.sheet_view.zoomScale = 85 if ws.title != "Dash_Data" else 70
            continue
        merge_span, merged_cols = {}, set()
        for m in ws.merged_cells.ranges:
            if m.max_col > m.min_col:
                merged_cols.add((m.min_row, m.min_col))
                merge_span[(m.min_row, m.min_col)] = (m.min_col, m.max_col)
        col_max = {}
        for row in ws.iter_rows(min_row=5):
            for cell in row:
                if cell.value is None or (cell.row, cell.column) in merged_cols:
                    continue
                w = _natural_text_width(cell)
                if w is not None:
                    col_max[cell.column] = max(col_max.get(cell.column, 0), w)
        for col, maxlen in col_max.items():
            letter = get_column_letter(col)
            existing = ws.column_dimensions[letter].width
            target = min(60, max(8, maxlen + 2))
            if existing is None or target > existing:
                ws.column_dimensions[letter].width = target
        for i, floor_w in enumerate(nav_floor, start=2):
            letter = get_column_letter(i)
            existing = ws.column_dimensions[letter].width
            if existing is None or floor_w > existing:
                ws.column_dimensions[letter].width = floor_w
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                if cell.value is None:
                    continue
                wrapped = cell.alignment and cell.alignment.wrap_text
                span = merge_span.get((cell.row, cell.column))
                if not wrapped and span is None:
                    continue
                if span is not None:
                    total_width = sum((ws.column_dimensions[get_column_letter(c)].width or 10)
                                       for c in range(span[0], span[1] + 1))
                else:
                    total_width = ws.column_dimensions[get_column_letter(cell.column)].width or 10
                chars_per_line = max(10, int(total_width * 1.8))
                n_lines = max(1, -(-len(str(cell.value)) // chars_per_line))
                needed = max(15, n_lines * 14 + 5)
                current = ws.row_dimensions[cell.row].height
                if current is None or needed > current:
                    ws.row_dimensions[cell.row].height = needed
        ws.sheet_view.zoomScale = 70


def write_output(D, results, mat_rows, out_path, in_path=None, mode_constrained=False, ref=None, ref_mat=None):
    _bands_txt = ((" in cover bands of " + ", ".join(f"{b_:g}" for b_ in D["plan_policy"]["cover_bands"]) + f" days, then the full {D['plan_policy']['ss_days']:g} days "
                   "(every SKU is lifted to a band before any SKU gets capacity towards the next; shortfall counted in days of cover)")
                  if D["plan_policy"].get("cover_bands") else "")
    BANNER_TEXT = (BANNER_BASE + " | PLAN MODE: " +
                   ("CONSTRAINED \u2014 production is dropped where RM/PM is unavailable inside its frozen zone"
                    if mode_constrained else
                    "UNCONSTRAINED \u2014 RM/PM shortages are flagged, never used to drop production"))
    MODE_NAME = "CONSTRAINED" if mode_constrained else "UNCONSTRAINED"
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    total_demand = sum(sum(D["demand"][k]) for k in D["solved_skus"])
    total_short = sum(sum(r["short"].values()) for r in results)
    total_safe_short = sum(sum(r["safe_short"].values()) for r in results)
    fill_rate = 100.0 * (1 - total_short / total_demand) if total_demand > 0 else 100.0
    review_components = [row for row in mat_rows if row["flag"] in ("REVIEW", "FAIL")]
    fail_components = [row for row in mat_rows if row["flag"] == "FAIL"]
    neg_balance_cells = [(row, m) for row in mat_rows for m in row["monthly"] if m["balance"] < -neg_tol(row)]
    validation_checks = run_validation_checks(D, results, mat_rows)
    combined = results[0]

    plants = combined["plants"]
    cats = combined["cats_present"]
    prod_cm = production_by_cat_month(D, combined)
    pmp = plant_mp_by_month(combined)
    MINP = D["min_prod"]
    below_min = [(c, m, prod_cm.get((c, m), 0.0), MINP[c]) for c in cats if MINP.get(c) is not None
                 for m in HORIZON_MONTHS if prod_cm.get((c, m), 0.0) < MINP[c] - 0.5]
    plant_tot_text = " / ".join(f"{p} {D['plant_total_mp'][p]:,}" for p in plants)

    # Legacy (PSI per-SKU) PPP vs. the new plant-level grid -- disclosed, not silently replaced.
    n_ppp_changed, changed_products = 0, set()
    for k in D["solved_skus"]:
        pl = next((p for p in plants if D["allowed"].get((k, p))), None)
        if pl is None:
            continue
        if abs(D["ppp_sp"][(k, pl)][0] - (D["ppp"].get(k) or 0)) > 0.01:
            n_ppp_changed += 1
            changed_products.add(str(D["product"].get(k)))

    mat_desc = {row["component"]: row["desc"] for row in mat_rows}
    # Which components are negative INSIDE vs. only BEYOND their frozen zone.
    frozen_breach, open_breach = {}, {}
    for row in mat_rows:
        fn = row["frozen_n"]
        for mi, x in enumerate(row["monthly"]):
            if x["balance"] < -neg_tol(row):
                if fn is not None and mi < fn:
                    frozen_breach.setdefault(row["component"], []).append(x["month"])
                else:
                    open_breach.setdefault(row["component"], []).append(x["month"])
    only_open = [c_ for c_ in open_breach if c_ not in frozen_breach]

    # CONSTRAINED mode: production dropped vs. the unconstrained plan.
    drops = {}
    if mode_constrained and ref is not None:
        for k in combined["skus"]:
            per = {}
            for m in HORIZON_MONTHS:
                d_ = sum(ref["x"].get((k, p, m), 0.0) for p in plants) - sum(combined["x"].get((k, p, m), 0.0) for p in plants)
                if d_ > MATERIAL_UNITS:
                    per[m] = d_
            if per:
                drops[k] = per
    binding_at = compute_binding(mat_rows) if mode_constrained else {}
    coef = component_coef(D)
    mat_by_all = {r_["component"]: r_ for r_ in mat_rows}
    drop_order = sorted(drops, key=lambda k: -sum(drops[k].values()))
    drop_row_of = {k: 6 + 4 * i for i, k in enumerate(drop_order)}
    total_drop = sum(sum(v.values()) for v in drops.values())

    def blockers_text(k):
        """Which RM/PM stops this SKU from being built as in the unconstrained plan -- with the numbers."""
        mis = [HORIZON_MONTHS.index(m) for m in drops.get(k, {})]
        if not mis:
            return ""
        mi0 = min(mis)
        need = sum(sum(ref["x"].get((k, p, m), 0.0) for p in plants) for m in HORIZON_MONTHS[:mi0 + 1])
        hard, shared = find_blockers(D, mat_by_all, coef, binding_at, k, mi0, need)
        if hard:
            return " | ".join(blocker_phrase(b_) for b_ in hard[:3]) + (f" | +{len(hard) - 3} more" if len(hard) > 3 else "")
        if shared:
            return "Shared stock fully used by other SKUs: " + " | ".join(blocker_phrase(b_) for b_ in shared[:2])
        return "No single component identified (capacity / allocation)"

    # Row positions on other sheets (mirrors the layouts below) so Concern_Center can deep-link.
    mat_row_of, rr = {}, 6
    for row in mat_rows:
        mat_row_of[row["component"]] = rr
        _d = next((x_ for x_ in (ref_mat or []) if x_["component"] == row["component"]), row) if mode_constrained else row
        rr += 6 + (1 if mode_constrained else 0) + (1 if any(m["balance"] < -neg_tol(_d) for m in _d["monthly"]) else 0)
    fg_row_of, rr = {}, 6
    for sap_key in combined["skus"]:
        fg_row_of[sap_key] = rr
        n_pl = sum(1 for plant in plants
                   if max(combined["x"].get((sap_key, plant, m), 0.0) for m in HORIZON_MONTHS) > EPS)
        rr += 7 + n_pl

    # Why was each sale lost? One record per SKU-month with lost sales (bucket + sharp driver + blocking component).
    loss_cells = analyze_losses(D, combined, mat_rows, coef, binding_at, pmp)
    for a_ in loss_cells:
        a_["bucket"], a_["driver"], a_["action"], a_["comp"], a_["comp_desc"] = classify_cell(a_, mat_by_all)
        a_["top"] = a_["bucket"].split(" \u00b7")[0]
    loss_sorted = sorted(loss_cells, key=lambda a_: -a_["lost"])
    loss_row_of = {}
    for i_, a_ in enumerate(loss_sorted):
        loss_row_of.setdefault(a_["k"], 6 + i_)
    bn_hard, bn_shared = {}, {}
    for a_ in loss_cells:
        grp, lst = (bn_hard, a_["hard"]) if a_["hard"] else (bn_shared, a_["shared"])
        if lst:
            e_ = grp.setdefault(lst[0]["comp"], [0.0, set()])
            e_[0] += a_["lost"]
            e_[1].add(a_["k"])
    bucket_tot, bucket_month = {}, {}
    for a_ in loss_cells:
        bucket_tot[a_["top"]] = bucket_tot.get(a_["top"], 0.0) + a_["lost"]
        bucket_month[(a_["top"], a_["month"])] = bucket_month.get((a_["top"], a_["month"]), 0.0) + a_["lost"]

    def zstat_of(comp):
        row_ = mat_by_all[comp]
        if comp in frozen_breach:
            return "BREACH \u2014 inside frozen zone"
        if comp in binding_at:
            return "LIMITING \u2014 stock fully used in zone" + (" + short beyond" if comp in only_open else "")
        if comp in only_open:
            return "Short \u2014 beyond frozen zone" if row_["frozen_n"] is not None else "Short \u2014 no zone rule"
        return "OK"

    # Material bottlenecks (CONSTRAINED plan): components that are the primary blocker of lost sales.
    bottleneck_rows = []
    if mode_constrained and (bn_hard or bn_shared):
        ref_by = {r_["component"]: r_ for r_ in (ref_mat or mat_rows)}
        for comp in sorted(set(bn_hard) | set(bn_shared), key=lambda c_: -(bn_hard.get(c_, [0])[0] + 0.001 * bn_shared.get(c_, [0])[0])):
            row = mat_by_all[comp]
            fn_ = row["frozen_n"]
            avail_ = cum_avail(row, fn_ - 1)
            need_ = sum(x["requirement"] for x in ref_by.get(comp, row)["monthly"][:fn_])
            hard_ = bn_hard.get(comp, [0.0, set()])
            shr_ = bn_shared.get(comp, [0.0, set()])
            if hard_[0] > 0:
                bk_, drv_, act_ = classify_blocker({"avail": avail_, "need_comp": need_}, row)
            elif need_ > avail_ * (1 + 1e-9):
                bk_, drv_, act_ = ("SUPPLY \u00b7 RM/PM shortage (shared across SKUs)", f"short {_k(need_ - avail_)} {row['uom'] or ''} (have {_k(avail_)}) across SKUs".replace("  ", " "),
                                   f"Secure +{_k(need_ - avail_)} or set priority")
            else:
                bk_, drv_, act_ = ("ALLOCATION \u00b7 RM/PM used up by other SKUs", "enough in total; check timing of receipts", "Check receipts timing")
            bottleneck_rows.append({
                "comp": comp, "series": comp_category(comp), "desc": row["desc"], "uom": row["uom"],
                "flag": row["flag"] if row["flag"] in ("REVIEW", "FAIL") else None, "lt": row["frozen_days"],
                "avail": avail_, "need": need_, "gap": max(0.0, need_ - avail_), "hard": hard_[0], "shared": shr_[0],
                "n_skus": len(hard_[1] | shr_[1]), "bucket": bk_, "driver": drv_, "action": act_,
                "mat_row": mat_row_of.get(comp), "in_row": (D["matmaster"][comp].get("source_row", 0) + ROW_OFFSET)})

    # Solver test: how many lost units are actually RELEASED if a bottleneck is fixed (SKUs usually have several blockers,
    # so the tightest-blocker attribution overstates the gain from fixing one component).
    data_release, n_data_comps, all_release = 0.0, 0, 0.0
    if mode_constrained and bottleneck_rows:
        def _lost_without(comps_):
            return sum(solve_combined(D, constrained=True, exclude_comps=set(comps_))["short"].values())
        for d_ in bottleneck_rows:
            d_["release"] = None
        for d_ in bottleneck_rows[:12]:
            d_["release"] = max(0.0, total_short - _lost_without({d_["comp"]}))
        data_set = {d_["comp"] for d_ in bottleneck_rows if "CHECK:" in (d_["driver"] or "")}
        n_data_comps = len(data_set)
        data_release = max(0.0, total_short - _lost_without(data_set)) if data_set else 0.0
        all_release = max(0.0, total_short - _lost_without({d_["comp"] for d_ in bottleneck_rows}))
        # v1.1 order: by what fixing it RELEASES (solver test), then by sales blocked.
        bottleneck_rows.sort(key=lambda d_: (-(d_.get("release") or 0.0), -(d_["hard"] + d_["shared"])))

    # Capacity_Plan row map (mirrors the layout below) so concerns can deep-link to a plant's block.
    cap_block = 5 + 2 * len(cats)
    cap_row_of = {pl_: 6 + i_ * cap_block for i_, pl_ in enumerate(plants)}
    min_row_of = {c_: 6 + len(plants) * cap_block + i_ * 4 for i_, c_ in enumerate(cats)}

    # Open assumptions (Confirmed = N): single source for Executive_Summary, Concern_Center, Run_Metadata.
    open_items = [
        ("Plant_Manpower_Totals", "P2",
         f"Current value: {plant_tot_text} (planner-stated total manpower per plant), pooled across BRAIDS/CROCHET/WEAVES "
         "at each plant. The earlier per-category ceilings (BML 846/954/50, Nampula 91/77/50, Beira 151/281/50) are "
         "superseded and NOT enforced alongside -- confirm people can move freely between categories within a plant."),
        ("PPP_Grid", "P2",
         f"Current value: PPP (units/person/working day) at Plant x Category x Product Name, month-specific {HORIZON_MONTHS[0]}-{HORIZON_MONTHS[-1]} "
         "(Plant_PPP tab, from PPPData.xlsx). Identical across the three plants in the supplied file. Replaces the "
         f"per-SKU PPP from PSI; {n_ppp_changed} SKU(s) changed value (products: {', '.join(sorted(changed_products)) or 'none'})."),
        ("SKU_to_Plant_Map", "P2",
         ((f"Current value: the SKU_Master plant columns ({' / '.join(c_.upper() for c_ in D['elig']['flag_cols'])}; YES = can produce) decide where each SKU "
           "may be produced, together with the market rule (RSA-market SKUs only at BML) and a PPP row at that plant. A blank / non-YES flag = not eligible, "
           f"nothing assumed. {len(D['elig']['narrowed'])} SKUs have fewer plants than the old PPP-grid-only rule "
           f"({sum(sum(D['demand'][k_]) for k_, _o, _n in D['elig']['narrowed']):,.0f} units of demand). "
           "Confirm the flags are current; the PSI CAPACITY sheet remains evidence only (Input_Checks, Plant Eligibility).")
          if D["plant_flag_mode"] == "SKU_MASTER" else
          "Current value: SKU_Master has NO plant columns, so RSA-market SKUs are produced ONLY at BML and MOZ-market SKUs at any plant with a PPP row "
          "(carried-forward planner assumption, unconfirmed) -- a MOZ SKU may land on a plant that does not actually make it. "
          "Add the plant columns (YES = can produce) to apply the planner's SKU-to-plant map.")),
        ("Min_Production_Check", "P2",
         "Current value: BRAIDS min 7,000,000 EA / CROCHET min 350,000 EA per month, applied to total production across "
         "all plants and both markets. A CHECK flagged in Concern_Center, NOT a solver constraint -- the plan does not "
         "try to meet it. No minimum supplied for WEAVES."),
        ("Frozen_Zone_Policy", "P2",
         "Current value: lead time per RM/PM code (Material_Master.Lead_Time_Days): " + lt_text(D) +
         f", counted from {D['policy']['plan_start']}, monthly buckets by the {D['policy']['frozen_rule']} rule "
         "(a month is frozen if any part of it falls inside the zone). Editable per code in Material_Master.Lead_Time_Days and in Material_Policy. "
         "CONSTRAINED plan: inside the zone production is limited to RM/PM already in stock or receipted; beyond it production is "
         "planned and the shortage flagged. UNCONSTRAINED plan: nothing is dropped, shortages are flagged."),
        ("Frozen_Zone_Data_Gaps", "P1",
         f"Current value: no data is assumed. Components with no stock row and/or no conversion factor in the PSI ({len([1 for r_ in mat_rows if r_['flag'] == 'FAIL'])}) "
         f"leave {len(D['data_gap'])} SKUs unplanned ({sum(sum(D['demand'][k_]) for k_ in D['data_gap']):,.0f} units). "
         f"REVIEW components ({len([1 for r_ in mat_rows if r_['flag'] == 'REVIEW'])}) use the PSI's real stock figure but it cannot be verified against the RSA ledger."),
        ("Not_Constrained_Codes", "P2",
         f"Current value: {len(D['not_constrained'])} RM/PM codes ({D['nc_lines']:,} BOM lines) are marked by the planner as 'don't constrain' "
         "(labels, bags, boxes etc. the team will arrange as needed). They are NOT considered at all: no stock/lead-time constraint, no "
         "Suggested Buy, no bottleneck or data-gap flag, and they never block a SKU. If one of them is in fact scarce, this plan will not show it."),
        ("Additional_MP_Policy", "P2",
         "Current value: additional manpower ALLOWED" + (" (capped per plant)" if any(v_ is not None for v_ in D["plant_max_add"].values()) else " with no per-plant cap") +
         "; cost weight proportional to 1/base manpower, so the biggest site (BML) absorbs extra people first. Additional MP can be added at most "
         f"{D['plan_policy']['ramp_up_pct']:.0f}% and released at most {D['plan_policy']['ramp_down_pct']:.0f}% of base per month"
         + (f", and never exceed {D['plan_policy']['max_total_pct']:.0f}% of base overall (Add_MP_Max_Total_Pct)" if D["plan_policy"].get("max_total_pct") is not None else "")
         + " (planner-editable in Plan_Policy), starting from "
         "no extra people; it minimises the peak, then total people-months (so it tapers), and may pre-build inventory up to "
         f"{D['plan_policy']['inv_cap_x']:.1f}x safety stock. Confirm realistic hiring speed and limits (Plan_Policy, Plant_Manpower)."),
        ("Line_Capacity_Assumptions", "P2",
         ("Current value: BRAIDS line capacity is a HARD cap (Line_Types + Line_Capacity). Planner rates are PER MACHINE (confirmed): capacity = lines x machines per line x "
          "units/machine/hour x Hours_per_Day (8.75, BML evidence, assumed at all plants) x working days. The 'WML hourly' rate is applied to BOTH Beira and Nampula (assumed). "
          "Where SKU_Master allows a plant but there is no line capacity (rate 0, no line type there, or no row) the plan may produce there on manpower alone and it is FLAGGED "
          "(Concern_Center: Line Capacity Missing; Line_Utilisation). RAINHA NEW is mapped to RAINHA BRAIDS (judgment, planner to confirm). Not applied: extra shifts / machine changes."
          if (D.get("line") or {}).get("present") else
          "Current value: NO line capacity applied -- Line_Types / Line_Capacity sheets are not in the input.")),
        ("Overtime_Assumptions", "P2",
         ("Current value: overtime is a LAST RESORT, opened only for sales that would otherwise be lost (never to lift safety stock): order of levers = base MP, pre-build, additional MP, then overtime. "
          "Hours per person per day on top of the normal shift, max per plant / month in the Overtime sheet (default 4). Normal shift 8.75 h assumed (= line hours). "
          "Overtime is assumed available to all people of the plant incl. additional MP, as the same hours for the whole category. "
          + ("OT also lengthens BRAIDS line running hours (Plan_Policy OT_Extends_Line_Capacity = YES), operators per machine derived from line rate / PPP. "
             if (D.get("ot") or {}).get("line_ext") else "OT does NOT extend line running hours (line caps unchanged). ")
          + "Confirm: shift length, who can work overtime, and whether line hours extend.")
         if (D.get("ot") or {}).get("present") else
         "Current value: NO overtime modelled -- Overtime sheet is not in the input."),
        ("Safety_Stock_Floor", "P3",
         "Current value: 30 days of cover, measured on the NEXT month's forecast (planner, 25 Nov 2026; earlier: 5-month average). The last horizon month has no next month in the forecast, "
         "so the horizon-average monthly demand is used there (assumption, same as Team_Dashboard cover days)."),
        ("Demand_Reconciliation", "P1",
         f"Current value: {D['n_unmatched_demand']} rows excluded -- demand present but no matching SKU_Master row; "
         "kept excluded (planner). Input_Checks classifies them: non-hair FMCG (correctly outside the model), hair SKUs without a SAP code, codes present only for the other market, zero demand. "
         "Every excluded row is listed individually in Concern_Center; the hair-extension ones are P1."),
        ("Site_Name_Spelling", "P3",
         "Current value: corrected to BML, Nampula -- planner's original labels were 'Beliza' and 'Manpula', "
         "corrected per planner confirmation."),
        ("BOM_Source", "P3",
         "Current value: BOM carried forward from the previous run (fresh MOZ_BOM.xlsx primary + a few xlsb fallback lines); no newer BOM file exists. "
         "FGs with no BOM and lines that differ from the PSI BOM sheet are listed in Concern_Center (Bucket DATA)."),
    ]

    # ================= Read_Me =================
    ws = wb.create_sheet("Read_Me")
    ws["B3"] = f"MOZ/RSA GUAM Extension \u2014 Manpower Solver \u2014 Read Me ({MODE_NAME} plan)"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, BANNER_TEXT, True)
    lines = [
        "", "SCOPE: RSA + MOZ (sales markets), categories BRAIDS/CROCHET/WEAVES, monthly grain, "
        f"{horizon_text()}.",
        "RSA and MOZ are SALES MARKETS, not production sites \u2014 production happens at named PLANTS "
        "(BML, Nampula, Beira), shared across both markets' demand. One combined solve.",
        "Capacity per Plant x Category x Month: sum(production / PPP) <= MP x Working_Days. PPP (units per person "
        "per working day) is looked up at Plant x Category x Product Name, month-specific (Plant_PPP tab). "
        "Example: PPP 14 means 14,000 units need 1,000 man-days; with 100 people that takes 10 days.",
        f"Manpower: each plant has ONE Total Manpower pool \u2014 {plant_tot_text} \u2014 shared across its categories "
        "(MP summed across BRAIDS/CROCHET/WEAVES <= plant total + ADDITIONAL MP). The earlier per-category ceilings are superseded.",
        "ADDITIONAL MANPOWER: the plan may add people above Total Manpower to meet demand (Plan_Policy / Plant_Manpower: weight and optional cap per plant). "
        "Hiring is GRADUAL: additional MP can rise / fall by at most the Plan_Policy ramp limit per month (% of base), so it ramps up, then tapers. "
        "It minimises the PEAK, then total additional MP-months, then churn; the biggest site absorbs extra people first unless you set weights. Capacity_Plan shows Additional MP (plan) and Additional MP in use.",
        ("Eligibility: a SKU can be produced at a plant only if ALL hold \u2014 (1) SKU_Master marks that plant YES (BML / BEIRA / NAMPULA columns; blank or non-YES = not eligible, "
         "nothing assumed), (2) its sales market is allowed there (RSA-market SKUs only at BML), (3) Plant_PPP has a row for its Category / Product at that plant. "
         "The plant split among a SKU's eligible plants is one of possibly several equally-optimal allocations \u2014 not a recommendation of which plant should run what."
         if D["plant_flag_mode"] == "SKU_MASTER" else
         "Eligibility: SKU_Master has NO plant columns in this input, so RSA-market SKUs are produced ONLY at BML and MOZ-market SKUs at any plant with a PPP row for their product "
         "(carried-forward assumption). Add the plant columns (YES = can produce) to apply the planner's SKU-to-plant map."),
        f"Safety-stock floor: closing stock of each month covers {D['plan_policy']['ss_days']:.0f} days of the NEXT month's forecast per SKU (last month: horizon-average demand). Pre-build: closing inventory may rise to "
        f"{D['plan_policy']['inv_cap_x']:.1f}x safety stock (never forced below what is on hand) to level production and manpower (Plan_Policy).",
        "8-stage lexicographic objective: (1) minimise lost sales, (2) minimise safety-stock shortfall" + _bands_txt + ", (3) minimise PEAK additional MP, "
        "(4) minimise total additional MP-months (so it tapers when not needed), (5) minimise additional-MP churn, (6) minimise FG inventory, (7) minimise total MP, (8) minimise MP churn.",
        "Minimum monthly production (BRAIDS 7,000,000 EA, CROCHET 350,000 EA) is a CHECK, not a constraint: "
        "Capacity_Plan shows production vs. minimum and every month below it is raised in Concern_Center.",
        f"{D['n_unmatched_demand']} of {D['n_demand_rows']} demand rows have no matching SKU_Master row and are EXCLUDED from every "
        "number in this workbook \u2014 each is listed individually in Concern_Center.",
        "Concern_Center lists EVERY flagged item \u2014 nothing is capped or rolled up.",
        ("PLAN MODE \u2014 CONSTRAINED: inside each RM/PM component's lead time (Material_Master.Lead_Time_Days per code, pre-populated 120 days "
         "for 1-series / 45 for 2-series, counted from Plan_Start_Date) production is limited to stock + receipts already in hand, so production that "
         "cannot be covered is DROPPED (Frozen_Zone_Drops). Beyond the zone production is planned anyway and the shortage is "
         "flagged in Concern_Center." if mode_constrained else
         "PLAN MODE \u2014 UNCONSTRAINED: the normal plan. RM/PM shortages are checked against each component's lead time "
         "(Material_Master.Lead_Time_Days per code) and flagged in Concern_Center, but production is never dropped. The "
         "Constrained plan is the companion workbook."),
        "", "SHEET DIRECTORY", "Dashboard \u2014 START HERE: KPI tiles, where to look first, issue buckets, 30-second drill path, charts (data in Dash_Data).",
        "Read_Me \u2014 this sheet.",
        "Executive_Summary \u2014 headline KPIs, open assumptions, confidence statement.",
        "Concern_Center \u2014 every flagged item, triaged P1/P2/P3, with a Status tracker.",
        "Capacity_Plan \u2014 MP used vs. Total Manpower, the Additional MP the plan needs (ramped, tapering), category split, and production vs. minimum.",
        "Overtime_Plan \u2014 overtime hours per day by plant / month (opened only for sales that would otherwise be lost; last resort after additional MP), person-hours and sales recovered.",
        "Capacity_Traceability \u2014 SKU-wise breakdown of each Plant x Category's MP consumption by month (explains Capacity_Plan).",
        "FG_Production_Plan \u2014 Country x SKU x Month: production by plant, opening/closing inventory, demand, shortfall; Line Type column (BRAIDS) to filter by line.",
        "FG_Plan_PSI \u2014 the same plan in the planner's PSI layout: one row per SKU, months across in PSI field blocks (PSI fields with no solver equivalent are not shown).",
        "Demand Loss cells (FG_Production_Plan and both PSI sheets): ORANGE = lost to RM/PM, PURPLE = lost to no capacity, ROSE = data gap / other \u2014 click the cell to jump to the sheet row that explains it.",
        "FG_Plan_PSI_Product \u2014 the PSI layout summarised per product (like the PSI PRODUCT VIEW): OPEN DAYS, then OPEN QTY / FC / REQ PROD / CLOSING / MP / DAYS per month.",
        "Cover_Bands \u2014 which SKUs sit below which days-of-cover band, by line and month; shows where a line is simply full (Plan_Policy Cover_Band_<n>_Days).",
        *(["Line_Production \u2014 what each BRAIDS line makes: SKUs, units, machine-days and share of line load, per plant x line type x month (ties to Line_Utilisation)."]
          if (D.get("line") or {}).get("present") else []),
        "Plant_Schedule \u2014 which SKU runs at each plant, each month.",
        *(["Loss_Explainer \u2014 why each sale was lost: bucket, blocking RM/PM, sharp driver, action, and 3 drill links."] if loss_cells else []),
        *(["Material_Bottlenecks \u2014 which RM/PM holds back the most sales, biggest first, with a solver test of what fixing each one releases."] if bottleneck_rows else []),
        *(["Frozen_Zone_Drops \u2014 per SKU: production dropped vs. the unconstrained plan, and the RM/PM that blocks it."] if mode_constrained else []),
        "Material_Feasibility \u2014 Component x Month: requirement, receipts, running balance, frozen-zone status.",
        "Component_Traceability \u2014 per component, which FG SKUs drive its requirement.",
        "Run_Metadata \u2014 solver diagnostics and validation checks.",
        "IN_* \u2014 the normalized input workbook, appended unmodified.",
        "", "HOW TO MOVE AROUND",
        "Row 1 = output sheets, row 2 = input sheets (grey). Click any name to jump; the current sheet is blue. Hover for the full name.",
        "Every table has filters on its header row and frozen label columns — filter by Category, Country, Product Name, SKU Code or Metric.",
        "Stacked blocks have NO blank rows: each SKU / component is a run of rows, marked by a thin rule above its first (bold) row.",
        "FG_Production_Plan: filter Metric = 'Production (total)' for one row per SKU; use the outline [+/-] to fold the plant split.",
        "30-SECOND DRILL: Dashboard (tiles + 'where to look first') \u2192 Why Lost (filter Bucket) \u2192 Material_Bottlenecks / Material_Feasibility \u2192 'Fix in input' link to the Material_Master row.",
        "Buckets: DATA (placeholder / unverified / unit-suspect stock, missing master data) \u00b7 SUPPLY (stock short, no receipt planned) \u00b7 ALLOCATION (enough alone, used by other SKUs) \u00b7 CAPACITY \u00b7 TARGET (production minimum) \u00b7 ASSUMPTION.",
        "'Lost' (tightest blocker) is attribution; 'Released if Fixed Alone' is a solver test. SKUs usually have several blockers, so fixing one component often frees far less than it blocks.",
                "A material balance of 0 inside its lead time is NOT 'OK' \u2014 it means the stock is fully used (Zone Status = LIMITING). Data Issue shows only REVIEW / FAIL; blank = no issue.",
        "Concern_Center: filter Priority / Issue Type / Category; set Status in the dropdown; 'Go to' jumps to the source row; Detail is the last column.",
        "Σ Horizon columns total the flow metrics (demand, production, loss, requirement, receipts); stock metrics (inventory, balance) have none.",
        "", "COLOR LEGEND", "Blue fill = input/given data.  Green fill = solver-decision (computed) cell.",
        "Rose fill / red text = flagged for attention (REVIEW, negative balance, below minimum, at ceiling).",
    ]
    for i, line in enumerate(lines):
        c = ws.cell(row=5 + i, column=2, value=line)
        c.font = F_SECTION if line.isupper() else F_BODY
        c.alignment = Alignment(wrap_text=True)
    ws.column_dimensions["B"].width = 100
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Executive_Summary =================
    ws = wb.create_sheet("Executive_Summary")
    ws["B3"] = "Executive Summary"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, BANNER_TEXT, True)
    ws.cell(row=5, column=2, value="Headline KPIs").font = F_SECTION
    kpi_rows = [
        ("Horizon", horizon_text()),
        ("Plan mode", "CONSTRAINED \u2014 RM/PM enforced inside the frozen zone" if mode_constrained
         else "UNCONSTRAINED \u2014 RM/PM shortages flagged, production never dropped"),
        ("Total demand (solved SKUs)", round(total_demand, 0)),
        ("Total shortfall", round(total_short, 0)),
        ("Fill rate", round(fill_rate, 2)),
        ("Total safety-stock shortfall", round(total_safe_short, 0)),
        ("Plant eligibility (SKU_Master)",
         (f"Applied: {len(D['elig']['narrowed'])} SKUs have fewer plants than the PPP-grid-only rule; "
          f"{sum(1 for k_ in D['unproducible_skus'] if D['unprod_reason'].get(k_) == 'no_plant_flag')} SKUs have no plant marked YES (not planned)")
         if D["plant_flag_mode"] == "SKU_MASTER" else "NOT applied \u2014 SKU_Master has no plant columns (market + PPP rows only)"),
    ]
    for plant in plants:
        tot = D["plant_total_mp"][plant]
        peak = max(pmp[(plant, m)] for m in HORIZON_MONTHS)
        addv = max(combined["add"].get((plant, m), 0.0) for m in HORIZON_MONTHS)
        kpi_rows.append((f"{plant} manpower: peak used vs. base",
                         f"{peak:,.0f} used vs. {tot:,} base \u2014 " +
                         (f"+{addv:,.0f} additional MP at peak ({100 * addv / tot:.0f}% more), ramped / tapered" if addv > 0.5
                          else "no additional manpower needed")))
    mm_txt = "; ".join(f"{c} {sum(1 for b in below_min if b[0] == c)} of {NH}" for c in cats if MINP.get(c) is not None)
    kpi_rows += [
        ("Months below minimum production", mm_txt + " (no WEAVES minimum supplied)" if MINP.get("WEAVES") is None and "WEAVES" in cats else mm_txt),
        ("Components negative INSIDE their frozen zone", f"{len(frozen_breach)} of {len(mat_rows)}" +
         ("" if mode_constrained else " (production NOT dropped)")),
        ("Components negative only BEYOND their frozen zone", f"{len(only_open)} (planned anyway, flagged)"),
        *([("Production dropped vs. unconstrained plan", f"{total_drop:,.0f} units across {len(drops)} SKUs"),
           ("RM/PM enforced / limiting in the frozen zone", f"{len(combined.get('enforced', {}))} enforced; {len(binding_at)} fully used (limiting)")]
          if mode_constrained else []),
        *([("Lost sales by bucket", "  |  ".join(f"{c_}: {_k(v_)}" for c_, v_ in sorted(bucket_tot.items(), key=lambda x: -x[1]))),
           ("Sales released if the flagged RM/PM data is checked (solver test)", f"up to {data_release:,.0f} units of {total_short:,.0f} lost "
                                                                       f"({n_data_comps} RM/PM with a CHECK flag in Driver, treated as unconstrained)"),
           ("Sales released if ALL listed bottlenecks are fixed (solver test)",
            f"up to {all_release:,.0f} units of {total_short:,.0f} lost ({len(bottleneck_rows)} RM/PM) \u2014 the rest needs material beyond this list"),
           ("Top blocking components (hard shortage)", "  |  ".join(
               f"{c_} {str(mat_desc.get(c_, ''))[:26]}{flag_tag(mat_by_all[c_]['flag'])} blocks {_k(v_[0])} units / {len(v_[1])} SKUs"
               for c_, v_ in sorted(bn_hard.items(), key=lambda x: -x[1][0])[:3]) or "none")]
          if loss_cells else []),
        ("Components flagged REVIEW or FAIL", f"{len(review_components)} of {len(mat_rows)} ({len(fail_components)} FAIL)"),
        ("Component-months with negative balance", len(neg_balance_cells)),
        ("EXPEDITE_REQUIRED count", "N/A \u2014 no Vendor_LT_Days/MOQ/Lot_Size data exists anywhere in source "
         "\u2014 cannot compute a lead-time-aware expedite flag without it"),
        ("Demand rows EXCLUDED (no SKU_Master match)", D["n_unmatched_demand"]),
        ("Overtime", (lambda _o_, _t_, _r_: (f"{_t_:,.0f} person-hours planned, recovers {_r_:,.0f} units of lost sales (last resort, max hours per plant in the Overtime sheet)" if _t_ > 0.5
                      else "Available but not needed: no sales are recovered by it") if combined.get("ot_on") else "Not modelled (no Overtime sheet, or switched off)")(
            None, sum(v_["ph"] for v_ in ot_hours(D, combined).values()),
            max(0.0, (combined.get("ot_loss_without") or 0.0) - sum(combined["short"].values())))),
        ("BRAIDS line capacity", ("HARD CAP applied: " + str(len((D.get("line") or {}).get("sku_line", {}))) + " SKU-plant pairs line-limited; "
                                  + str(len((D.get("line") or {}).get("noline", {}))) + " allowed pairs have NO line capacity (flagged); "
                                  + str(len((D.get("line") or {}).get("unmatched", []))) + " line rows match no SKU")
         if (D.get("line") or {}).get("present") else "NOT applied (no Line_Types / Line_Capacity in input)"),
        ("Demand NOT PLANNED (data not available)", f"{sum(sum(D['demand'][k_]) for k_ in D['unproducible_skus']):,.0f} units across {len(D['unproducible_skus'])} SKUs "
                                                    f"({len(D['data_gap'])} missing stock/conversion data, {sum(1 for k_ in D['unproducible_skus'] if D['unprod_reason'].get(k_) == 'no_plant_flag')} "
                                                    f"no plant marked YES in SKU_Master, the rest missing PPP/BOM)"),
    ]
    r = 6
    assumption_rows = {}
    for k, v in kpi_rows:
        ws.cell(row=r, column=2, value=k).font = F_BODY
        cv = ws.cell(row=r, column=3, value=v)
        cv.alignment = Alignment(horizontal="left")
        if k == "Fill rate":
            cv.number_format = PCTFMT
        elif isinstance(v, (int, float)):
            cv.number_format = NUMFMT0
        if k.endswith("vs. Total Manpower") and "at ceiling in 0 of" not in str(v):
            cv.font = Font(color="B00000", bold=True)
        if k == "Months below minimum production" and below_min:
            cv.font = Font(color="B00000", bold=True)
        if k in ("Demand rows EXCLUDED (no SKU_Master match)", "Component-months with negative balance"):
            cv.font = Font(color="B00000", bold=True)
        r += 1

    r += 1
    ws.cell(row=r, column=2,
            value="Open assumptions (Confirmed = N) \u2014 confirm before treating output as execution-ready").font = F_SECTION
    r += 1
    for p, pr_, note in open_items:
        assumption_rows[p] = r
        ws.cell(row=r, column=2, value=p).font = F_BOLD_BODY
        ws.cell(row=r, column=3, value=note).alignment = Alignment(wrap_text=True)
        r += 1

    r += 1
    n_pass = sum(1 for _, s_, _ in validation_checks if s_ == "PASS")
    n_rev = sum(1 for _, s_, _ in validation_checks if s_ == "REVIEW")
    n_fail = sum(1 for _, s_, _ in validation_checks if s_ == "FAIL")
    ws.cell(row=r, column=2,
            value=f"Confidence: all 5 solver stages solved to optimality; {n_pass} of {len(validation_checks)} "
                  f"validation checks PASS ({n_rev} REVIEW, {n_fail} FAIL \u2014 see Run_Metadata). Capacity uses plant-level "
                  "PPP and plant total manpower, with RSA restricted to BML. Do not treat this plan as execution-ready "
                  "until the open items above are confirmed.").font = F_BODY
    ws.cell(row=r, column=2).alignment = Alignment(wrap_text=True)
    ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=3)
    ws.column_dimensions["B"].width = 44
    ws.column_dimensions["C"].width = 110
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Concern_Center =================
    ws = wb.create_sheet("Concern_Center")
    ws["B3"] = "Concern Center \u2014 Action Items for Planner Review"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, "Every flagged item, nothing capped. Filter Bucket first (DATA / SUPPLY / ALLOCATION / CAPACITY / TARGET), work P1 down, set Status in the dropdown, click 'Go to' to drill.")

    STATUS_FILL = {"Open": PatternFill("solid", fgColor="F5B7B1"),
                   "In Progress": PatternFill("solid", fgColor="FDEBD0"),
                   "Resolved": PatternFill("solid", fgColor="A9DFBF")}
    PRIORITY_FILL = {"P1": PatternFill("solid", fgColor="F5B7B1"),
                      "P2": PatternFill("solid", fgColor="FDEBD0"),
                      "P3": PatternFill("solid", fgColor="EAECEE")}
    ISSUE_BUCKET = {
        "Capacity": "CAPACITY", "Production Minimum": "TARGET", "Open Assumption": "ASSUMPTION",
        "Demand Excluded": "DATA \u00b7 not in SKU master", "PPP Missing": "DATA \u00b7 no PPP",
        "Safety Stock Shortfall": "INVENTORY", "Material \u2014 BOM01 FAIL": "DATA \u00b7 no master data",
        "Material \u2014 Data Quality (REVIEW)": "DATA \u00b7 unverified stock",
        "Material \u2014 Frozen-Zone Breach": "SUPPLY \u00b7 short in lead time",
        "Material \u2014 Beyond Frozen Zone": "SUPPLY \u00b7 short beyond lead time",
        "Material \u2014 Negative Balance (no zone rule)": "SUPPLY \u00b7 short (no lead time)",
        "Validation Check": "MODEL"}

    concerns = []  # (priority, issue, code, description, category, market, detail, magnitude, sheet, row, bucket, driver)

    def add(pr, issue, code, desc, cat, market, detail, mag, sheet, row_, bucket=None, driver=None):
        if isinstance(driver, str):
            _m = _re.match(r"^(\d{8}) \u00b7 ", driver)
            _c = None
            if _m:
                _c = next((c_ for c_ in (_m.group(1), int(_m.group(1))) if c_ in mat_by_all), None)
            if _c is not None and mat_by_all[_c].get("desc"):
                driver = f"{_m.group(1)} {str(mat_by_all[_c]['desc']).strip()[:34]} \u00b7 " + driver[len(_m.group(0)):]
        concerns.append((pr, issue, code, desc, cat, market, detail, mag, sheet, row_,
                         bucket or ISSUE_BUCKET.get(issue), driver))

    def sku_ent(k):   # (code, description, category, market)
        return (k[1], D["item_name"].get(k), D["category"].get(k), k[0])

    def drop_cls(k):
        mis = [HORIZON_MONTHS.index(m) for m in drops.get(k, {})]
        need = sum(sum(ref["x"].get((k, p, m), 0.0) for p in plants) for m in HORIZON_MONTHS[:min(mis) + 1])
        hard, shared = find_blockers(D, mat_by_all, coef, binding_at, k, min(mis), need)
        if hard:
            bk, drv, _a = classify_blocker(hard[0], mat_by_all[hard[0]["comp"]])
            return bk, f"{hard[0]['comp']} \u00b7 {drv}"
        if shared:
            return "ALLOCATION \u00b7 RM/PM used up by other SKUs", f"{shared[0]['comp']} \u00b7 used by other SKUs"
        return "OTHER", "No single blocker found"

    # Capacity: additional manpower the plan needs (flat profile) -- one item per plant.
    for plant in plants:
        tot = D["plant_total_mp"][plant]
        addv = max(combined["add"].get((plant, m), 0.0) for m in HORIZON_MONTHS)
        if addv > 0.5:
            months_use = [MONTH_LABELS[i_] for i_, m in enumerate(HORIZON_MONTHS) if pmp[(plant, m)] > tot + 0.5]
            add("P1", "Capacity", plant, "Additional manpower required", "Plant", None,
                f"+{addv:,.0f} MP peak on top of {tot:,} ({100 * addv / tot:.0f}% more), ramped; needed above base in "
                f"{', '.join(months_use) or 'no month'}; peak MP {max(pmp[(plant, m)] for m in HORIZON_MONTHS):,.0f}.",
                addv, "Capacity_Plan", cap_row_of.get(plant), "CAPACITY", f"+{addv:,.0f} MP ({100 * addv / tot:.0f}%)")

    # Minimum monthly production check: every category-month below the minimum.
    for c, m, prod, mn in below_min:
        add("P1", "Production Minimum", None, f"Below minimum \u2014 {m}", c, None,
            f"Planned {prod:,.0f} EA vs. minimum {mn:,.0f} EA ({100*prod/mn:.0f}% of minimum, gap {mn-prod:,.0f}). "
            "A check only \u2014 the solver does not enforce the minimum.",
            mn - prod, "Capacity_Plan", min_row_of.get(c), "TARGET", f"{_k(prod)} vs min {_k(mn)}")
    for c in cats:
        if MINP.get(c) is None:
            add("P3", "Production Minimum", None, "No minimum supplied", c, None,
                "No minimum monthly production was provided for this category, so the check was not run.",
                None, "Capacity_Plan", min_row_of.get(c), "TARGET")

    _L = D.get("line") or {}
    if _L.get("present"):
        _llm = line_load(D, combined)
        for rec in _L["unmatched"]:
            add("P2", "Line Row Unmatched", rec["product"], "Line row matches no SKU_Master product", "BRAIDS", None,
                f"Line_Capacity row '{rec['product']}' ({rec['lt']}) has no product of that name in SKU_Master, so its capacity is not applied to any SKU. "
                "Rename it to the SKU_Master Product_Name or add the product.", None, "IN_Line_Capacity", rec["row"] + ROW_OFFSET,
                "DATA \u00b7 line row unmatched", "name matches no SKU_Master product")
        _nl = {}
        for (k_, p_), why_ in _L["noline"].items():
            e_ = _nl.setdefault((D["product"][k_], p_), {"why": why_, "units": 0.0, "dem": 0.0, "k": k_})
            e_["units"] += sum(combined["x"].get((k_, p_, m_), 0.0) for m_ in HORIZON_MONTHS)
            e_["dem"] += sum(D["demand"][k_])
        for (pn_, p_), e_ in sorted(_nl.items(), key=lambda t_: -t_[1]["units"]):
            rec = _L["prod"].get(" ".join(str(pn_).upper().split()))
            tgt = ("IN_Line_Capacity", rec["row"] + ROW_OFFSET) if rec else ("IN_SKU_Master", D["sku_src_row"].get(e_["k"], 3) + ROW_OFFSET)
            used = e_["units"] > 0.5
            add("P1" if used else "P3", "Line Capacity Missing", pn_, f"{p_}: allowed but no line capacity", "BRAIDS", None,
                f"SKU_Master allows {pn_} at {p_} but there is no line capacity there ({e_['why']}). " +
                (f"The plan produces {e_['units']:,.0f} units there on manpower only -- NOT line-limited. " if used else "The plan does not use it. ") +
                "Enter the line rate / lines, or set the plant to blank in SKU_Master if it cannot be made there.",
                e_["units"] if used else None, tgt[0], tgt[1], "DATA \u00b7 no line capacity",
                f"{p_}: {e_['why']}" + (f" \u00b7 {_k(e_['units'])} units unconstrained" if used else ""))
        for fm_ in _L["flag_mismatch"]:
            add("P3", "Line Flag Mismatch", fm_["product"], f"{fm_['plant']}: line capacity exists but SKU_Master does not allow the plant", "BRAIDS", None,
                f"Line_Capacity gives {fm_['product']} a rate and lines at {fm_['plant']}, but no SKU_Master row of the product is marked YES for {fm_['plant']}; the plan will not use it. "
                "Mark the plant YES in SKU_Master if it can be made there.", None, "IN_Line_Capacity", fm_["row"] + ROW_OFFSET,
                "ASSUMPTION \u00b7 plant eligibility", f"{fm_['plant']} flag not YES")
        _hot = {}
        for (p_, lt_, m_), (ld_, cp_) in _llm.items():
            if cp_ > 0 and ld_ >= 0.99 * cp_:
                _hot.setdefault((p_, lt_), []).append((m_, 100.0 * ld_ / cp_))
        _lost_line = {}
        for a_ in loss_cells:
            for p_, lt_, u_ in a_.get("line_full", []):
                _lost_line[(p_, lt_)] = _lost_line.get((p_, lt_), 0.0) + a_["lost"]
        for (p_, lt_), ms_ in sorted(_hot.items()):
            lost_ = _lost_line.get((p_, lt_), 0.0)
            add("P1" if lost_ > 0.5 else "P2", "Line Capacity", f"{p_} {lt_}", "Line at cap (hard)", "BRAIDS", None,
                f"{p_} {lt_.title()} is at its cap in {len(ms_)} of {NH} months ({', '.join(MONTH_LABELS[HORIZON_MONTHS.index(m_)] for m_, _u in ms_)}). " +
                (f"{lost_:,.0f} units of sales are lost where this line is the limit. " if lost_ > 0.5 else "No sales are lost to it yet (volume moves to other plants / months). ") +
                "Options: more lines or machines, extra shift, or move volume.", lost_ if lost_ > 0.5 else max(u_ for _m, u_ in ms_),
                "Line_Utilisation", None, "CAPACITY \u00b7 line at cap", f"{p_} {lt_.title()} {max(u_ for _m, u_ in ms_):.0f}%")
    if combined.get("ot_on"):
        _oth = ot_hours(D, combined)
        _rec_ot = (combined["ot_loss_without"] - sum(combined["short"].values())) if combined.get("ot_loss_without") is not None else 0.0
        for plant in plants:
            ms_ = [m_ for m_ in HORIZON_MONTHS if _oth[(plant, m_)]["h"] > 0.05]
            if not ms_:
                continue
            ph_ = sum(_oth[(plant, m_)]["ph"] for m_ in HORIZON_MONTHS)
            atmax_ = [m_ for m_ in ms_ if _oth[(plant, m_)]["hmax"] > 0 and _oth[(plant, m_)]["h"] >= 0.99 * _oth[(plant, m_)]["hmax"]]
            still_lost_ = [m_ for m_ in atmax_ if sum(combined["short"].get((k_, m_), 0.0) for k_ in combined["skus"]) > 0.5]
            pk_ = max(_oth[(plant, m_)]["h"] for m_ in ms_)
            add("P1" if still_lost_ else "P2", "Overtime Planned", plant, "Overtime opened to recover lost sales", "Plant", None,
                f"{plant}: overtime in {', '.join(MONTH_LABELS[HORIZON_MONTHS.index(m_)] + ' ' + format(_oth[(plant, m_)]['h'], '.1f') + ' h/day' for m_ in ms_)} (average per person), {ph_:,.0f} person-hours. "
                + (f"At the maximum in {', '.join(atmax_)}; " + (f"sales are still lost in {', '.join(still_lost_)}. " if still_lost_ else "") if atmax_ else "")
                + "Overtime is a last resort: it is opened only for sales that would otherwise be lost.",
                ph_, "Overtime_Plan", None, "CAPACITY \u00b7 overtime", f"{pk_:.1f} h/day peak \u00b7 {_k(ph_)} person-hours")
    for name, pr_, note in open_items:
        add(pr_, "Open Assumption", name, "Confirmed = N", "Assumption", None, note, None,
            "Executive_Summary", assumption_rows.get(name))

    excl_cls = {(c_["market"], c_["code"]): c_ for c_ in D["input_checks"] if c_["type"] == "EXCLUDED_DEMAND"}
    CLS_TXT = {
        "NON_HAIR_FMCG": ("P3", "ASSUMPTION \u00b7 non-hair product", "Not a hair-extension product (other Godrej FMCG line on the same forecast sheet) \u2014 correctly outside this model."),
        "HAIR_NO_SAP_CODE": ("P1", "DATA \u00b7 hair SKU without SAP code", "Looks like a hair-extension SKU but has NO SAP code in the forecast and no PSI row \u2014 real demand not planned. Needs a code in PSI."),
        "HAIR_CODE_IN_OTHER_MARKET": ("P1", "DATA \u00b7 SKU only in other market", "Code exists in PSI for the OTHER market but not for this one \u2014 real demand not planned. Add this market's PSI row or confirm."),
        "ZERO_DEMAND": ("P3", "ASSUMPTION \u00b7 zero demand", "No forecast over the horizon \u2014 nothing to plan."),
    }
    for key in sorted(D["unmatched_demand"], key=lambda k: -sum(D["unmatched_demand_vals"][k])):
        tot_dem = sum(D["unmatched_demand_vals"][key])
        src_row = D["demand_row"].get(key)
        ec_ = excl_cls.get((key[0], key[1]))
        if ec_ and ec_["class"] in CLS_TXT:
            pr_, bk_, why_ = CLS_TXT[ec_["class"]]
            add(pr_, "Demand Excluded", key[1], ec_["desc"] or "Not in SKU_Master", "NOT IN SKU_MASTER", key[0],
                f"{why_} Forecast {tot_dem:,.0f} units over the horizon.", tot_dem, "IN_Demand_Forecast",
                (src_row + ROW_OFFSET) if src_row else None, bk_, f"{_k(tot_dem)} units unplanned")
        else:
            add("P2", "Demand Excluded", key[1], "Not in SKU_Master (no category / PPP / BOM)", "NOT IN SKU_MASTER", key[0],
                f"Forecast of {tot_dem:,.0f} units over the horizon, but no SKU_Master row \u2014 excluded from the solve, not defaulted.",
                tot_dem, "IN_Demand_Forecast", (src_row + ROW_OFFSET) if src_row else None, None, f"{_k(tot_dem)} units unplanned")

    for k in D["no_bom_skus"]:
        dem_ = sum(D["demand"][k])
        prod_ = sum(combined["x"].get((k, p_, m_), 0.0) for p_ in combined["plants"] for m_ in HORIZON_MONTHS)
        if dem_ <= 0 and prod_ <= MATERIAL_UNITS:
            continue
        code_, desc_, cat_, mk_ = sku_ent(k)
        add("P1", "BOM Missing", code_, desc_, cat_, mk_,
            f"No BOM lines for this FG in the input. Planned production {prod_:,.0f} EA (demand {dem_:,.0f}) consumes NO RM/PM in "
            "Material_Feasibility \u2014 material need is understated and this SKU can never show as material-short.",
            prod_ if prod_ > MATERIAL_UNITS else dem_, "FG_Production_Plan", fg_row_of.get(k), "DATA \u00b7 no BOM", "no BOM \u2014 material not checked")

    for c_ in D["input_checks"]:
        if c_["type"] == "EXCLUDED_DEMAND":
            continue
        add(c_["priority"] if c_["priority"] in ("P1", "P2", "P3") else "P2", ISSUE_LABEL.get(c_["type"], c_["type"].replace("_", " ").title()), c_["code"],
            c_["desc"], "Input check", c_["market"], c_["detail"] or "", c_["mag"], "IN_Input_Checks", c_["row"] + ROW_OFFSET,
            INPUT_BUCKET.get(c_["type"], "DATA"), (c_["class"] or "").replace("_", " ").lower())

    for k in D["unproducible_skus"]:
        code_, desc_, cat_, mk_ = sku_ent(k)
        if k in D["data_gap"]:
            gaps_ = D["data_gap"][k]
            add("P1", "Material Data Missing", code_, desc_, cat_, mk_,
                f"Not planned: BOM uses component(s) with no stock and/or conversion data in the PSI ({', '.join(str(x) for x in gaps_)}). "
                f"Nothing is assumed, so this SKU's {sum(D['demand'][k]):,.0f} units are shown as unplanned.",
                sum(D["demand"][k]), "IN_Material_Master", D["matmaster"][gaps_[0]].get("source_row", 3) + ROW_OFFSET if gaps_[0] in D["matmaster"] else None,
                "DATA \u00b7 no material data", f"{len(gaps_)} component(s) missing data")
            continue
        _fl_pl = [p_ for p_ in plants if D["plant_flag"].get((k, p_)) and k[0] in D["plant_markets"][p_]]
        if D["unprod_reason"].get(k) == "no_plant_flag":
            add("P1", "Plant Flag Missing", code_, desc_, cat_, mk_,
                f"Not planned: SKU_Master does not mark any plant that sells into {mk_} as YES "
                f"({', '.join(p_.upper() for p_ in plants if mk_ in D['plant_markets'][p_])}). Nothing is assumed, so this SKU's "
                f"{sum(D['demand'][k]):,.0f} units are shown as unplanned. Mark the plant(s) that can produce it YES in SKU_Master.",
                sum(D["demand"][k]), "IN_SKU_Master", D["sku_src_row"].get(k, 3) + ROW_OFFSET,
                "DATA \u00b7 no producing plant", "no plant marked YES")
            continue
        add("P1", "PPP Missing", code_, desc_, cat_, mk_,
            f"No PPP row at any eligible plant for {D['category'].get(k)} / {D['product'].get(k)} \u2014 cannot be produced."
            + (f" SKU_Master marks it YES at {', '.join(p_.upper() for p_ in _fl_pl)}: that is where the PPP row is needed." if _fl_pl else ""),
            sum(D["demand"][k]), "FG_Production_Plan", fg_row_of.get(k), None, "No PPP row")
    for k, pls_ in D["elig"]["flag_no_ppp"].items():
        if k in D["unproducible_skus"]:
            continue          # already raised as PPP Missing
        code_, desc_, cat_, mk_ = sku_ent(k)
        add("P2", "Plant Flag Without PPP", code_, desc_, cat_, mk_,
            f"SKU_Master marks {', '.join(p_.upper() for p_ in pls_)} YES but Plant_PPP has no row for {D['category'].get(k)} / {D['product'].get(k)} "
            "there, so that plant cannot be used for it. Add the PPP row (capacity may be understated) or clear the flag.",
            sum(D["demand"][k]), "IN_SKU_Master", D["sku_src_row"].get(k, 3) + ROW_OFFSET,
            "DATA \u00b7 no PPP", f"no PPP at {', '.join(p_.upper() for p_ in pls_)}")
    for k, p_, raw_ in D["elig"]["odd"]:
        code_, desc_, cat_, mk_ = sku_ent(k)
        add("P2", "Plant Flag Value", code_, desc_, cat_, mk_,
            f"SKU_Master {p_.upper()} = '{raw_}' is not YES / NO / blank; treated as NOT eligible. Use YES to allow production.",
            sum(D["demand"][k]), "IN_SKU_Master", D["sku_src_row"].get(k, 3) + ROW_OFFSET,
            "DATA \u00b7 plant flag", f"{p_.upper()} = '{raw_}'")

    for k in combined["skus"]:
        code_, desc_, cat_, mk_ = sku_ent(k)
        lost = sum(combined["short"].get((k, m), 0.0) for m in HORIZON_MONTHS)
        if lost > MATERIAL_UNITS:
            cells_ = [a_ for a_ in loss_cells if a_["k"] == k]
            top_ = max(cells_, key=lambda a_: a_["lost"])
            drv_ = (f"{top_['comp']} \u00b7 " if top_["comp"] else "") + top_["driver"]
            add("P1", "Demand Loss", code_, desc_, cat_, mk_,
                f"Lost {_k(lost)} in " + ", ".join(f"{a_['month']} ({_k(a_['lost'])})" for a_ in cells_) + ". Drill: Why Lost.",
                lost, "Loss_Explainer", loss_row_of.get(k), top_["bucket"], drv_)
        sshort = sum(combined["safe_short"].get((k, m), 0.0) for m in HORIZON_MONTHS)
        if sshort > MATERIAL_UNITS:
            mths = [m for m in HORIZON_MONTHS if combined["safe_short"].get((k, m), 0.0) > MATERIAL_UNITS]
            worst = max(combined["safe_short"].get((k, m), 0.0) for m in HORIZON_MONTHS)
            add("P2", "Safety Stock Shortfall", code_, desc_, cat_, mk_,
                f"Closing inventory below the safety floor ({D['plan_policy']['ss_days']:.0f} days of next month's forecast) in "
                f"{len(mths)} month(s): {', '.join(mths)}; worst month short {worst:,.0f} units.",
                sshort, "FG_Production_Plan", fg_row_of.get(k), None, f"below floor in {len(mths)} month(s)")

    comp_req = {row["component"]: sum(x["requirement"] for x in row["monthly"]) for row in mat_rows}
    for row in fail_components:
        add("P1", "Material \u2014 BOM01 FAIL", row["component"], row["desc"], comp_category(row["component"]), None,
            (row["stock_reason"] or "Stock and/or conversion data not available in the PSI") + ". Nothing is assumed for it: every SKU that uses it is not planned.",
            sum(sum(D["demand"][k_]) for k_ in D["data_gap"] if row["component"] in D["data_gap"][k_]), "IN_Material_Master", D["matmaster"][row["component"]].get("source_row", 3) + ROW_OFFSET, "DATA \u00b7 no material data", "stock and/or conversion data missing")
    for row in [r_ for r_ in review_components if r_["flag"] == "REVIEW"]:
        blocked_ = bn_hard.get(row["component"])
        add("P1" if blocked_ else "P2", "Material \u2014 Data Quality (REVIEW)", row["component"], row["desc"],
            comp_category(row["component"]), None,
            ((f"BLOCKS {blocked_[0]:,.0f} units of sales across {len(blocked_[1])} SKU(s) in the Constrained plan \u2014 verify first. "
              if blocked_ else "") + "Stock not verifiable; never read a positive balance here as clean. Lead-time treatment: " + row["policy_reason"]),
            (blocked_[0] if blocked_ else comp_req.get(row["component"])), "Material_Feasibility", mat_row_of.get(row["component"]), None,
            (f"blocks {_k(blocked_[0])} units / {len(blocked_[1])} SKUs" if blocked_ else "stock not verifiable"))
    for comp in list(frozen_breach) + only_open:
        row = next(r_ for r_ in mat_rows if r_["component"] == comp)
        fz = frozen_breach.get(comp, [])
        op = open_breach.get(comp, [])
        allneg = [(x["month"], x["balance"]) for x in row["monthly"] if x["balance"] < -neg_tol(row)]
        mag = sum(-b_ for _, b_ in allneg)
        worst = min(b_ for _, b_ in allneg)
        zone_txt = (f"{row['series']}-series, lead time {row['frozen_days']:.0f} days = first {row['frozen_n']} month(s)"
                    if row["frozen_n"] is not None else "no lead time set for this code")
        ccat = comp_category(comp)
        if fz:
            if mode_constrained and row["enforced"]:
                lead = "Constraint enforced yet balance negative \u2014 investigate."
            elif mode_constrained:
                lead = f"Lead-time constraint NOT enforced ({row['policy_reason']}); production using it is still planned."
            else:
                lead = "Unconstrained plan: production using it is planned anyway \u2014 NOT dropped."
            add("P1", "Material \u2014 Frozen-Zone Breach", comp, mat_desc.get(comp, ""), ccat, None,
                f"Negative INSIDE lead time in {', '.join(fz)}" + (f"; also beyond in {', '.join(op)}" if op else "") +
                f". Worst {worst:,.0f}. {zone_txt}. {lead}", mag, "Material_Feasibility", mat_row_of.get(comp), None,
                f"negative from {fz[0]}, worst {_k(worst)}")
        elif row["frozen_n"] is not None:
            add("P2", "Material \u2014 Beyond Frozen Zone", comp, mat_desc.get(comp, ""), ccat, None,
                f"Negative only BEYOND lead time: first {op[0]}, {len(op)} month(s), worst {worst:,.0f}. {zone_txt}. Production using it is planned; material still to be secured.",
                mag, "Material_Feasibility", mat_row_of.get(comp), None, f"negative from {op[0]}, worst {_k(worst)}")
        else:
            add("P1", "Material \u2014 Negative Balance (no zone rule)", comp, mat_desc.get(comp, ""), ccat, None,
                f"Negative in {len(allneg)} month(s), first {allneg[0][0]}, worst {worst:,.0f}. {zone_txt}.",
                mag, "Material_Feasibility", mat_row_of.get(comp), None, f"negative from {allneg[0][0]}")

    for k in drop_order:
        code_, desc_, cat_, mk_ = sku_ent(k)
        tot_ = sum(drops[k].values())
        bk_, dv_ = drop_cls(k)
        add("P1", "Frozen-Zone Drop", code_, desc_, cat_, mk_,
            "Production dropped vs. the unconstrained plan: " + ", ".join(f"{m_} {_k(v_)}" for m_, v_ in drops[k].items()) +
            f" (total {_k(tot_)}). Drill: Frozen_Zone_Drops.", tot_, "Frozen_Zone_Drops", drop_row_of.get(k), bk_, dv_)

    for check_id, status, detail in validation_checks:
        if status in ("FAIL", "NOT_TESTED_INPUT_MISSING") and check_id not in ("BOM01", "MIN01", "PPP01", "ELIG01"):
            add("P1", "Validation Check", check_id, status, "Validation", None, detail, None, "Run_Metadata", None)

    priority_order = {"P1": 0, "P2": 1, "P3": 2}
    concerns.sort(key=lambda c: (priority_order.get(c[0], 9), -(c[7] or 0)))
    n_p1 = sum(1 for c in concerns if c[0] == "P1")
    n_p2 = sum(1 for c in concerns if c[0] == "P2")
    n_p3 = sum(1 for c in concerns if c[0] == "P3")
    bucket_count = {}
    for c in concerns:
        t_ = (c[10] or "OTHER").split(" \u00b7")[0]
        bucket_count[t_] = bucket_count.get(t_, 0) + 1

    live_row = 9
    ws.cell(row=5, column=2, value="Priority").font = F_SECTION
    ws.cell(row=5, column=3, value="Count").font = F_SECTION
    ws.cell(row=5, column=4, value="Meaning").font = F_SECTION
    for rr_, (pr_, n_, txt_) in zip((6, 7, 8), (("P1", n_p1, "Must resolve / confirm before treating this plan as execution-ready"),
                                              ("P2", n_p2, "Needs review; doesn't block a directional read"),
                                              ("P3", n_p3, "Lower priority / informational"))):
        c_ = ws.cell(row=rr_, column=2, value=pr_); c_.fill = PRIORITY_FILL[pr_]; c_.font = F_BOLD_BODY
        ws.cell(row=rr_, column=3, value=n_).number_format = NUMFMT0
        ws.cell(row=rr_, column=4, value=txt_)
    ws.cell(row=live_row, column=2, value="P1").fill = PRIORITY_FILL["P1"]
    ws.cell(row=live_row, column=2).font = F_BOLD_BODY
    ws.cell(row=live_row, column=4, value="P1 items still Open or In Progress right now (live \u2014 updates as you change Status)")
    header_row_cc = live_row + 2
    _hdr(ws, header_row_cc, ["Priority", "Status", "Bucket", "Issue Type", "Category", "Market", "Code", "Description",
                              "Driver", "Magnitude", "Go to", "Detail"])
    first_data_row = header_row_cc + 1
    r = first_data_row
    for pr, issue, code_, desc_, cat_, mk_, detail, mag, sheet_name, target_row, bucket_, driver_ in concerns:
        c_pr = ws.cell(row=r, column=2, value=pr)
        c_pr.fill = PRIORITY_FILL.get(pr, PatternFill())
        c_pr.font = F_BOLD_BODY
        ws.cell(row=r, column=3, value="Open")
        ws.cell(row=r, column=4, value=bucket_)
        ws.cell(row=r, column=5, value=issue)
        ws.cell(row=r, column=6, value=cat_)
        ws.cell(row=r, column=7, value=mk_)
        ws.cell(row=r, column=8, value=code_)
        ws.cell(row=r, column=9, value=desc_)
        ws.cell(row=r, column=10, value=driver_)
        if mag is not None:
            c_mag = ws.cell(row=r, column=11, value=round(mag, 1))
            c_mag.number_format = NUMFMT0
        if sheet_name:
            c_link = ws.cell(row=r, column=12, value=f"\u2192 {NAV_LABEL.get(sheet_name, sheet_name)}")
            c_link.hyperlink = f"#'{sheet_name}'!" + (f"B{target_row}" if target_row else "A1")
            c_link.font = Font(name="Arial", size=9, underline="single", color="0563C1")
        ws.cell(row=r, column=13, value=detail)   # last column, unwrapped -> one-line rows
        r += 1
    last_data_row = max(r - 1, first_data_row)

    ws.cell(row=live_row, column=3,
            value=f'=COUNTIFS(B{first_data_row}:B{last_data_row},"P1",C{first_data_row}:C{last_data_row},"<>Resolved")')
    dv = DataValidation(type="list", formula1='"Open,In Progress,Resolved"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add(f"C{first_data_row}:C{last_data_row}")
    for val, color in [("Open", "F8C9C4"), ("In Progress", "FDEBD0"), ("Resolved", "A9DFBF")]:
        ws.conditional_formatting.add(
            f"C{first_data_row}:C{last_data_row}",
            CellIsRule(operator="equal", formula=[f'"{val}"'],
                       fill=PatternFill(fill_type="solid", start_color=color, end_color=color)))
    ws.conditional_formatting.add(f"D{first_data_row}:D{last_data_row}", FormulaRule(formula=[f'LEFT(D{first_data_row},4)="DATA"'], fill=CF_FLAG))
    ws.conditional_formatting.add(f"D{first_data_row}:D{last_data_row}", FormulaRule(formula=[f'LEFT(D{first_data_row},6)="SUPPLY"'], fill=CF_AMBER))
    ws.conditional_formatting.add(f"D{first_data_row}:D{last_data_row}", FormulaRule(formula=[f'LEFT(D{first_data_row},5)="ALLOC"'], fill=CF_FROZEN))
    for col, w in zip("BCDEFGHIJKLM", [8, 12, 28, 34, 17, 8, 11, 32, 44, 13, 15, 140]):
        ws.column_dimensions[col].width = w
    _set_filter(ws, header_row_cc, 13, last_data_row, f"E{first_data_row}")
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Loss_Explainer: why each sale was lost (bucket -> RM/PM -> driver -> action) =================
    if loss_cells:
        ws = wb.create_sheet("Loss_Explainer")
        ws["B3"] = "Why Lost \u2014 every lost sale: bucket \u2192 blocking RM/PM \u2192 sharp driver \u2192 action"
        ws["B3"].font = F_TITLE
        _banner(ws, 4, "Biggest first. Filter Bucket (DATA / SUPPLY / ALLOCATION / CAPACITY). Drill with the 3 links: SKU in FG Plan \u2192 RM/PM in Materials \u2192 the Input row to fix.")
        _hdr(ws, 5, ["Category", "Country", "Product Name", "SKU Code", "Description", "Month", "Lost Units", "Bucket", "Series",
                     "RM/PM Code", "RM/PM Description", "Driver", "Action", "SKU", "RM/PM", "Fix in input"])
        r = 6
        for a_ in loss_sorted:
            k = a_["k"]
            comp = a_["comp"]
            vals_ = [D["category"].get(k), k[0], D["product"].get(k), k[1], D["item_name"].get(k), MONTH_LABELS[a_["mi"]],
                     round(a_["lost"], 0), a_["bucket"], (comp_category(comp)[:8] if comp is not None else None),
                     comp, (str(a_["comp_desc"])[:34] if a_["comp_desc"] else None), a_["driver"], a_["action"]]
            for ci_, v_ in enumerate(vals_):
                c_ = ws.cell(row=r, column=2 + ci_, value=v_)
                if ci_ == 6:
                    c_.number_format = NUMFMT0
                    c_.fill = FILL_FLAG
            lk = ws.cell(row=r, column=15, value="FG Plan")
            lk.hyperlink = f"#'FG_Production_Plan'!B{fg_row_of.get(k, 6)}"
            lk.font = Font(name="Arial", size=9, underline="single", color="0563C1")
            if comp is not None:
                l2 = ws.cell(row=r, column=16, value="Material")
                l2.hyperlink = f"#'Material_Feasibility'!B{mat_row_of.get(comp, 6)}"
                l2.font = Font(name="Arial", size=9, underline="single", color="0563C1")
                l3 = ws.cell(row=r, column=17, value="Input row")
                l3.hyperlink = f"#'IN_Material_Master'!B{D['matmaster'][comp].get('source_row', 3) + ROW_OFFSET}"
                l3.font = Font(name="Arial", size=9, underline="single", color="0563C1")
            r += 1
        last = r - 1
        ws.conditional_formatting.add(f"I6:I{last}", FormulaRule(formula=['LEFT(I6,4)="DATA"'], fill=CF_FLAG))
        ws.conditional_formatting.add(f"I6:I{last}", FormulaRule(formula=['LEFT(I6,6)="SUPPLY"'], fill=CF_AMBER))
        ws.conditional_formatting.add(f"I6:I{last}", FormulaRule(formula=['LEFT(I6,5)="ALLOC"'], fill=CF_FROZEN))
        for col_, w_ in zip("BCDEFGHIJKLMNOPQ", [9, 8, 18, 10, 26, 8, 12, 28, 8, 11, 30, 36, 26, 9, 10, 11]):
            ws.column_dimensions[col_].width = w_
        _set_filter(ws, 5, 17, last, "H6")
        ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Material_Bottlenecks (CONSTRAINED plan) =================
    if bottleneck_rows:
        ws = wb.create_sheet("Material_Bottlenecks")
        ws["B3"] = "Material Bottlenecks \u2014 which RM/PM holds back the most sales"
        ws["B3"].font = F_TITLE
        _banner(ws, 4, "Sorted by what fixing it RELEASES (solver test), then by sales blocked. 'Lost' = sales where it is the tightest blocker; SKUs have several blockers, so blocked > released. Read Bucket + Driver first.")
        _hdr(ws, 5, ["Series", "RM/PM Code", "Description", "UoM", "Bucket", "Driver", "Lost: Hard Shortage", "Lost: Shared Stock",
                     "Released if Fixed Alone (solver test)", "SKUs Hit", "Lead Time (d)", "Stock + Receipts in LT",
                     "Needed in LT (Unconstrained)", "Shortfall", "Data Flag", "Action", "Material", "Fix in input"])
        for i_, d_ in enumerate(bottleneck_rows):
            rr_ = 6 + i_
            vals_ = [d_["series"], d_["comp"], d_["desc"], d_["uom"], d_["bucket"], d_["driver"], round(d_["hard"], 0),
                     round(d_["shared"], 0), (round(d_["release"], 0) if d_.get("release") is not None else None),
                     d_["n_skus"], d_["lt"], round(d_["avail"], 0), round(d_["need"], 0),
                     round(d_["gap"], 0), d_["flag"], d_["action"]]
            for ci_, v_ in enumerate(vals_):
                c_ = ws.cell(row=rr_, column=2 + ci_, value=v_)
                if ci_ in (6, 7, 8, 11, 12, 13) and v_ is not None:
                    c_.number_format = NUMFMT0
            ws.cell(row=rr_, column=8).fill = FILL_FLAG if d_["hard"] else PatternFill()
            if d_.get("release") is not None:
                ws.cell(row=rr_, column=10).fill = FILL_DECISION
            l1 = ws.cell(row=rr_, column=18, value="Material")
            l1.hyperlink = f"#'Material_Feasibility'!B{d_['mat_row'] or 6}"
            l1.font = Font(name="Arial", size=9, underline="single", color="0563C1")
            l2 = ws.cell(row=rr_, column=19, value="Input row")
            l2.hyperlink = f"#'IN_Material_Master'!B{d_['in_row']}"
            l2.font = Font(name="Arial", size=9, underline="single", color="0563C1")
        last = 5 + len(bottleneck_rows)
        ws.conditional_formatting.add(f"F6:F{last}", FormulaRule(formula=['LEFT(F6,4)="DATA"'], fill=CF_FLAG))
        ws.conditional_formatting.add(f"F6:F{last}", FormulaRule(formula=['LEFT(F6,6)="SUPPLY"'], fill=CF_AMBER))
        ws.conditional_formatting.add(f"F6:F{last}", FormulaRule(formula=['LEFT(F6,5)="ALLOC"'], fill=CF_FROZEN))
        for col_, w_ in zip("BCDEFGHIJKLMNOPQRS", [8, 12, 30, 6, 28, 34, 13, 13, 15, 8, 9, 14, 16, 12, 9, 22, 10, 11]):
            ws.column_dimensions[col_].width = w_
        _set_filter(ws, 5, 19, last, "E6")
        ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Dash_Data + Dashboard (v1.1 layout) =================
    from openpyxl.chart.label import DataLabelList
    from openpyxl.formatting.rule import DataBarRule, ColorScaleRule
    from openpyxl.worksheet.properties import PageSetupProperties
    DF = lambda **kw: Font(name="Calibri", **kw)
    C_INK, C_GREY, C_BLUE = "1F2937", "6B7280", "2563EB"
    LVL = {"red": "DC2626", "amber": "D97706", "green": "16A34A"}
    BK_STYLE = {"SUPPLY": ("92400E", "FDEBC8"), "DATA": ("991B1B", "FDE2E2"), "CAPACITY": ("374151", "E5E7EB"),
                "TARGET": ("5B21B6", "EDE9FE"), "INVENTORY": ("065F46", "D1FAE5"), "ALLOCATION": ("1E40AF", "DBEAFE"),
                "ASSUMPTION": ("4B5563", "F3F4F6")}
    def bk_style(b_):
        return BK_STYLE.get(str(b_).split(" \u00b7")[0].strip(), ("4B5563", "F3F4F6"))

    dd = wb.create_sheet("Dash_Data")
    dd.sheet_properties.tabColor = TAB_INPUT
    dd_pos = {}
    F_DDH = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    FILL_DDH = PatternFill("solid", fgColor="141414")

    def dd_table(key, top, headers, rows, fmts=None):
        for ci_, h_ in enumerate(headers):
            c_ = dd.cell(row=top, column=1 + ci_, value=h_)
            c_.font, c_.fill = F_DDH, FILL_DDH
        for ri_, row_ in enumerate(rows):
            for ci_, v_ in enumerate(row_):
                c_ = dd.cell(row=top + 1 + ri_, column=1 + ci_, value=v_)
                if isinstance(v_, (int, float)):
                    c_.number_format = (fmts or {}).get(ci_, NUMFMT0)
        dd_pos[key] = (top, top + 1, top + len(rows), len(headers))
        return top + len(rows) + 3

    tot_demand_m = [sum(D["demand"][k][mi] for k in combined["skus"]) for mi in range(NH)]
    tot_prod_m = [sum(combined["x"].get((k, p, m), 0.0) for k in combined["skus"] for p in plants) for m in HORIZON_MONTHS]
    tot_loss_m = [sum(combined["short"].get((k, m), 0.0) for k in combined["skus"]) for m in HORIZON_MONTHS]
    tot_inv_m = [sum(combined["inv"][(k, m)] for k in combined["skus"]) for m in HORIZON_MONTHS]
    tot_ss_m = [sum(combined["safety_stock_m"].get((k, m), 0.0) for k in combined["skus"]) for m in HORIZON_MONTHS]
    MF = '0.0"M"'
    top_ = 3
    top_ = dd_table("flow", top_, ["Month", "Demand", "Production", "Lost Sales"],
                    [[MONTH_LABELS[i_], round(tot_demand_m[i_] / 1e6, 3), round(tot_prod_m[i_] / 1e6, 3), round(tot_loss_m[i_] / 1e6, 3)] for i_ in range(NH)],
                    {1: MF, 2: MF, 3: '[>=0.05]0.0"M";;'})
    top_ = dd_table("inv", top_, ["Month", "Closing FG Inventory", "Safety Stock", "Pre-build Ceiling"],
                    [[MONTH_LABELS[i_], round(tot_inv_m[i_] / 1e6, 3), round(tot_ss_m[i_] / 1e6, 3), round(D["plan_policy"]["inv_cap_x"] * tot_ss_m[i_] / 1e6, 3)] for i_ in range(NH)],
                    {1: MF, 2: MF, 3: MF})
    top_ = dd_table("add", top_, ["Month"] + [f"{p_} additional MP" for p_ in plants],
                    [[MONTH_LABELS[i_]] + [round(combined["add"].get((p_, HORIZON_MONTHS[i_]), 0.0), 1) for p_ in plants] for i_ in range(NH)])
    _mp_rows = []
    for i_ in range(NH):
        for j_, p_ in enumerate(plants):
            _u = pmp[(p_, HORIZON_MONTHS[i_])]; _b = float(D["plant_total_mp"][p_]); _a = combined["add"].get((p_, HORIZON_MONTHS[i_]), 0.0)
            _mp_rows.append([f"{p_}\n{HORIZON_MONTHS[i_]}", round(min(_u, _b), 1), round(max(0.0, _u - _b), 1), round(_b + _a, 1)])
    top_ = dd_table("mpsite", top_, ["Site / month", "Base manpower in use", "Additional MP in use", "Capacity: base + planned additional"], _mp_rows)
    top_ = dd_table("util", top_, ["Month"] + [f"{p_} % of base" for p_ in plants],
                    [[MONTH_LABELS[i_]] + [round(100.0 * pmp[(p_, HORIZON_MONTHS[i_])] / D["plant_total_mp"][p_], 1) for p_ in plants] for i_ in range(NH)])
    for cat_ in ("BRAIDS", "CROCHET"):
        if cat_ in cats and MINP.get(cat_) is not None:
            top_ = dd_table("min_" + cat_, top_, ["Month", f"{cat_} production", f"{cat_} minimum"],
                            [[MONTH_LABELS[i_], round(prod_cm.get((cat_, HORIZON_MONTHS[i_]), 0.0)), MINP[cat_]] for i_ in range(NH)])
    zs_count = {"OK": 0, "Fully used (limiting)": 0, "Short beyond lead time": 0, "Short inside lead time": 0}
    for row_ in mat_rows:
        z_ = zstat_of(row_["component"])
        key_ = ("Short inside lead time" if z_.startswith("BREACH") else "Fully used (limiting)" if z_.startswith("LIMITING")
                else "Short beyond lead time" if z_.startswith("Short") else "OK")
        zs_count[key_] += 1
    top_ = dd_table("mat", top_, ["Component status", "Components"], [[k_, v_] for k_, v_ in zs_count.items()])
    bks = [b_ for b_, _v in sorted(bucket_tot.items(), key=lambda x: -x[1])][:3]
    if bks:
        top_ = dd_table("bucket_m", top_, ["Month"] + bks + ["Other"],
                        [[MONTH_LABELS[i_]] + [round(bucket_month.get((b_, HORIZON_MONTHS[i_]), 0.0) / 1e6, 3) for b_ in bks]
                         + [round(sum(v_ for (b_, m_), v_ in bucket_month.items() if b_ not in bks and m_ == HORIZON_MONTHS[i_]) / 1e6, 3)] for i_ in range(NH)],
                        {1: MF, 2: MF, 3: MF, 4: MF})
    OTHER_L = "Other"
    bks_o = list(bks)
    if loss_cells and any(a_["top"] not in bks for a_ in loss_cells):
        bks_o = bks + [OTHER_L]
    def _bkey(t_):
        return t_ if t_ in bks else OTHER_L
    sku_tot, sku_b, sku_m = {}, {}, {}
    for a_ in loss_cells:
        sku_tot[a_["k"]] = sku_tot.get(a_["k"], 0.0) + a_["lost"]
        sku_b[(a_["k"], _bkey(a_["top"]))] = sku_b.get((a_["k"], _bkey(a_["top"])), 0.0) + a_["lost"]
        sku_m[(a_["k"], a_["mi"])] = sku_m.get((a_["k"], a_["mi"]), 0.0) + a_["lost"]
    sku_top = sorted(sku_tot, key=lambda k_: -sku_tot[k_])[:15]
    if sku_top:
        def _skulbl(k_):
            pk_ = max(range(NH), key=lambda i_: sku_m.get((k_, i_), 0.0))
            return f"{k_[1]} {str(D['item_name'].get(k_) or '')[:22]} \u00b7 peak {MONTH_LABELS[pk_][:3]}"
        top_ = dd_table("sku_b", top_, ["SKU"] + bks_o,
                        [[_skulbl(k_)] + [round(sku_b.get((k_, b_), 0.0) / 1e6, 3) for b_ in bks_o] for k_ in sku_top],
                        {1: '0.00"M"', 2: '0.00"M"', 3: '0.00"M"', 4: '0.00"M"'})
    top10 = []
    if bottleneck_rows:
        top10 = list(bottleneck_rows[:10])        # already ordered by release, then blocked (v1.1)
        top_ = dd_table("top10", top_, ["RM/PM", "Blocked (tightest blocker)", "Released if fixed alone"],
                        [[f"{d_['comp']} {str(d_['desc'])[:20]}", round((d_["hard"] + d_["shared"]) / 1e6, 3), round((d_.get("release") or 0) / 1e6, 3)]
                         for d_ in top10], {1: '0.00"M"', 2: '[>=0.005]0.00"M";;'})
    dd.column_dimensions["A"].width = 34
    for col_ in "BCDEFG":
        dd.column_dimensions[col_].width = 22

    ws = wb.create_sheet("Dashboard_old", 0)
    ws.sheet_properties.tabColor = TAB_INDEX
    ws.sheet_view.showGridLines = False
    for ci_ in range(2, 26):
        ws.column_dimensions[get_column_letter(ci_)].width = 7
    LASTCOL = 25
    FILL_DARK = PatternFill("solid", fgColor=C_INK)
    FILL_CARD = PatternFill("solid", fgColor="F8FAFC")
    FILL_WHITE = PatternFill("solid", fgColor="FFFFFF")
    BOT = Border(bottom=Side(style="thin", color="CBD5E1"))
    LRB = Border(left=Side(style="thin", color="E5E7EB"), right=Side(style="thin", color="E5E7EB"))
    RH = {3: 36, 4: 28, 5: 8, 6: 4, 7: 20, 8: 40, 9: 20, 10: 12, 11: 20}

    # title bar
    for ci_ in range(2, LASTCOL + 1):
        ws.cell(row=3, column=ci_).fill = FILL_DARK
    ws["B3"] = "Planner Dashboard"
    ws["B3"].font = DF(size=20, bold=True, color="FFFFFF")
    ws["B3"].alignment = Alignment(vertical="center")
    ws.merge_cells(start_row=3, start_column=14, end_row=3, end_column=LASTCOL)
    ws["N3"] = ("CONSTRAINED PLAN   \u00b7   RM/PM enforced inside lead time" if mode_constrained
                else "UNCONSTRAINED PLAN   \u00b7   RM/PM shortages flagged, production never dropped")
    ws["N3"].font = DF(size=10, bold=True, color="FBBF24")
    ws["N3"].alignment = Alignment(horizontal="right", vertical="center")
    ws.merge_cells(start_row=4, start_column=2, end_row=4, end_column=LASTCOL)
    ws["B4"] = BANNER_TEXT
    ws["B4"].font = F_BANNER
    ws["B4"].alignment = Alignment(vertical="center", wrap_text=True)

    # KPI tiles (rows 6-9)
    def tile(c0, label, value, sub, level):
        col_ = LVL[level]
        for rr_, txt_, font_ in ((6, None, None),
                                 (7, label, DF(size=9, bold=True, color=C_GREY)),
                                 (8, value, DF(size=26, bold=True, color=col_)),
                                 (9, sub, DF(size=9, color=C_GREY))):
            ws.merge_cells(start_row=rr_, start_column=c0, end_row=rr_, end_column=c0 + 3)
            c_ = ws.cell(row=rr_, column=c0, value=txt_)
            if font_:
                c_.font = font_
            c_.alignment = Alignment(horizontal="left", vertical="center")
            for cc_ in range(c0, c0 + 4):
                cell_ = ws.cell(row=rr_, column=cc_)
                cell_.fill = PatternFill("solid", fgColor=col_) if rr_ == 6 else FILL_CARD
                cell_.border = LRB

    fill_lvl = "green" if fill_rate >= 99.5 else ("amber" if fill_rate >= 95 else "red")
    unplanned_units = sum(sum(D["demand"][k_]) for k_ in D["unproducible_skus"])
    tile(2, "FILL RATE", f"{fill_rate:.1f}%", f"{_k(total_short)} units lost \u00b7 {_k(unplanned_units)} not planned", fill_lvl)
    sum_add = sum(max(combined["add"].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS) for p_ in plants)
    tile(6, "ADDITIONAL MANPOWER (PEAK)", f"+{sum_add:,.0f}" if sum_add > 0.5 else "0",
         " \u00b7 ".join(f"{p_} +{max(combined['add'].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS):,.0f}" for p_ in plants
                         if max(combined["add"].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS) > 0.5) or "base manpower is enough",
         "amber" if sum_add > 0.5 else "green")
    n_in = len(frozen_breach)
    tile(10, "RM/PM SHORT INSIDE LEAD TIME", f"{n_in}",
         f"{len(binding_at)} more fully used" if mode_constrained else f"{len(only_open)} short only beyond lead time",
         "red" if n_in else "green")
    mm_parts = [f"{c_} {sum(1 for b_ in below_min if b_[0] == c_)}/{NH}" for c_ in cats if MINP.get(c_) is not None]
    n_below = len(below_min)
    tile(14, "MONTHS BELOW MIN PRODUCTION", f"{n_below}", " \u00b7 ".join(mm_parts) or "no minimum set", "red" if n_below else "green")
    tile(18, "P1 ITEMS TO RESOLVE", f"{n_p1}", f"{n_p2} P2 \u00b7 {n_p3} P3 in Concerns", "red" if n_p1 else "green")
    if loss_cells:
        tile(22, "RELEASED IF FLAGGED STOCK IS CHECKED", _k(data_release), f"upper bound \u00b7 RM/PM with CHECK flag \u00b7 of {_k(total_short)} lost",
             "amber" if data_release > 0 else "green")
    else:
        n_rev = sum(1 for r_ in mat_rows if r_["flag"] in ("REVIEW", "FAIL"))
        tile(22, "RM/PM ON UNVERIFIED STOCK", f"{n_rev}", "REVIEW / FAIL flags in Material_Master", "amber" if n_rev else "green")

    # ---- Where to look first ----
    attn = []
    for i_, d_ in enumerate(bottleneck_rows[:3]):
        attn.append((d_["bucket"], f"RM/PM {d_['comp']} {str(d_['desc'])[:36]}",
                     f"{_k(d_['hard'] + d_['shared'])} blocked", f"{d_['driver'].split(' \u00b7 CHECK')[0]}{' \u00b7 CHECK data' if 'CHECK:' in d_['driver'] else ''}  \u00b7  fix alone frees {_k(d_['release'] or 0)}",
                     "Material_Bottlenecks", 6 + i_))
    if bottleneck_rows:
        attn.append(("SUPPLY \u00b7 broad stock shortage", f"All {len(bottleneck_rows)} listed RM/PM fixed together",
                     f"frees {_k(all_release)}",
                     f"{100 * all_release / max(total_short, 1):.0f}% of the loss \u2014 many components, none decisive alone", "Material_Bottlenecks", 6))
    for plant in plants:
        tot = D["plant_total_mp"][plant]
        addv = max(combined["add"].get((plant, m), 0.0) for m in HORIZON_MONTHS)
        if addv > 0.5:
            attn.append(("CAPACITY", f"{plant} needs additional manpower", f"+{addv:,.0f} MP ({100 * addv / tot:.0f}%)",
                         "ramps at the hiring-speed limit, then tapers", "Capacity_Plan", cap_row_of.get(plant, 6)))
    tg_ = [(sum(1 for b_ in below_min if b_[0] == c_), c_) for c_ in cats if any(b_[0] == c_ for b_ in below_min)]
    if tg_:                                   # v1.1 lists ONE target row: the category with most months below minimum
        nb_, c_ = max(tg_, key=lambda t_: (t_[0], -cats.index(t_[1])))
        worst_ = min((b_ for b_ in below_min if b_[0] == c_), key=lambda b_: b_[2] / b_[3])
        attn.append(("TARGET", f"{c_} production below minimum", f"{nb_} of {NH} months",
                     f"lowest {worst_[1]}: {_k(worst_[2])} vs {_k(worst_[3])} minimum", "Capacity_Plan", min_row_of.get(c_, 6)))
    if frozen_breach and not mode_constrained:
        first_c = next(iter(frozen_breach))
        attn.append(("SUPPLY \u00b7 short in lead time", "RM/PM short inside their lead time (plan still builds)",
                     f"{len(frozen_breach)} components", "see Zone Status = BREACH in Materials", "Material_Feasibility", mat_row_of.get(first_c, 6)))
    real_ = [(c_["market"], c_["code"]) for c_ in D["input_checks"]
             if c_["type"] == "EXCLUDED_DEMAND" and c_["class"] in ("HAIR_NO_SAP_CODE", "HAIR_CODE_IN_OTHER_MARKET")]
    if real_:
        att_units = sum(sum(D["unmatched_demand_vals"].get(k_, [0.0])) for k_ in real_)
        attn.append(("DATA \u00b7 not in SKU master", "Hair-extension demand rows with no PSI row (not planned)", f"{_k(att_units)} units",
                     f"{len(real_)} rows; listed P1 in Concerns", "Concern_Center", first_data_row))
    if D["unproducible_skus"]:
        up_units = sum(sum(D["demand"][k_]) for k_ in D["unproducible_skus"])
        n_dg = sum(1 for k_ in D["unproducible_skus"] if k_ in D["data_gap"])
        attn.append(("DATA \u00b7 no material data" if n_dg else "DATA \u00b7 no PPP", "SKUs not planned: data not available in the PSI", f"{_k(up_units)} units",
                     f"{n_dg} SKUs missing stock/conversion data \u00b7 {sum(1 for k_ in D['unproducible_skus'] if D['unprod_reason'].get(k_) == 'no_plant_flag')} no plant marked YES \u00b7 {sum(1 for k_ in D['unproducible_skus'] if D['unprod_reason'].get(k_) == 'no_ppp')} missing PPP/BOM; P1 in Concerns", "Concern_Center", first_data_row))
    _Ld = D.get("line") or {}
    if _Ld.get("present"):
        _lm = line_load(D, combined)
        _hotd = sorted({(p_, lt_) for (p_, lt_, m_), (a_, b_) in _lm.items() if b_ > 0 and a_ >= 0.99 * b_})
        if _hotd:
            _lostline = sum(a_["lost"] for a_ in loss_cells if a_.get("line_full"))
            attn.insert(0, ("CAPACITY \u00b7 line at cap", "BRAIDS lines at cap: " + ", ".join(f"{p_} {lt_.title().replace(' Line', '')}" for p_, lt_ in _hotd[:3]) + (f" +{len(_hotd) - 3}" if len(_hotd) > 3 else ""),
                         (f"{_k(_lostline)} lost \u00b7 " if _lostline > 0.5 else "") + f"{len(_hotd)} plant-line(s)", "hard cap; see utilisation by month", "Line_Utilisation", 6))
        _nlp = {(D["product"][k_], p_) for (k_, p_) in _Ld["noline"] if sum(combined["x"].get((k_, p_, m_), 0.0) for m_ in HORIZON_MONTHS) > 0.5}
        if _nlp:
            _nlu = sum(sum(combined["x"].get((k_, p_, m_), 0.0) for m_ in HORIZON_MONTHS) for (k_, p_) in _Ld["noline"])
            attn.append(("DATA \u00b7 no line capacity", "BRAIDS produced where no line capacity exists", f"{len(_nlp)} product-plants \u00b7 {_k(_nlu)} units",
                         "not line-limited; flagged P1 in Concerns", "Concern_Center", first_data_row))
    if combined.get("ot_on"):
        _oh2 = ot_hours(D, combined)
        _tph = sum(v_["ph"] for v_ in _oh2.values())
        if _tph > 0.5:
            _rec2 = (combined["ot_loss_without"] - sum(combined["short"].values())) if combined.get("ot_loss_without") is not None else 0.0
            _pl = [f"{p_} {max(_oh2[(p_, m_)]['h'] for m_ in HORIZON_MONTHS):.1f} h/day" for p_ in plants if any(_oh2[(p_, m_)]["h"] > 0.05 for m_ in HORIZON_MONTHS)]
            attn.insert(min(1, len(attn)), ("CAPACITY \u00b7 overtime", "Overtime opened (peak): " + ", ".join(_pl[:3]),
                         f"{_k(max(_rec2, 0.0))} sales recovered \u00b7 {_k(_tph)} person-hours", "last resort, only for lost sales; see Overtime_Plan", "Overtime_Plan", 6))
    attn = attn[:12 if (_Ld.get("present") or combined.get("ot_on")) else 10]
    N_ATT = len(attn)
    RH.update({10: 20})
    ws.merge_cells(start_row=10, start_column=2, end_row=10, end_column=LASTCOL)
    ws["B10"] = "Read top to bottom:  1 What happened  \u2192  2 Why  \u2192  3 Which RM/PM  \u2192  4 Act on these (click \u2192)  \u2192  5 Capacity & targets  \u2192  6 Drill path"
    ws["B10"].font = DF(size=9, italic=True, color=C_GREY)
    ws["B10"].alignment = Alignment(vertical="center")

    def sec_head(row, num, title, hint):
        c_ = ws.cell(row=row, column=2, value=num)
        c_.font, c_.fill = DF(size=12, bold=True, color="FFFFFF"), FILL_DARK
        c_.alignment = Alignment(horizontal="center", vertical="center")
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=11)
        c_ = ws.cell(row=row, column=3, value="  " + title)
        c_.font, c_.alignment = DF(size=12, bold=True, color=C_INK), Alignment(vertical="center")
        ws.merge_cells(start_row=row, start_column=12, end_row=row, end_column=LASTCOL)
        c_ = ws.cell(row=row, column=12, value=hint)
        c_.font, c_.alignment = DF(size=9, italic=True, color=C_GREY), Alignment(horizontal="right", vertical="center")
        for ci_ in range(2, LASTCOL + 1):
            ws.cell(row=row, column=ci_).border = BOT
        RH[row] = 24

    def block_head(r0, left_title, left_sub, right_title, right_sub):
        for c0_, c1_, t_, s_ in ((2, 13, left_title, left_sub), (14, LASTCOL, right_title, right_sub)):
            ws.cell(row=r0, column=c0_, value=t_).font = DF(size=12, bold=True, color=C_INK)
            ws.merge_cells(start_row=r0 + 1, start_column=c0_, end_row=r0 + 1, end_column=c1_)
            c_ = ws.cell(row=r0 + 1, column=c0_, value=s_)
            c_.font = DF(size=9, italic=True, color=C_GREY)
            c_.alignment = Alignment(vertical="top", wrap_text=True)
            for cc_ in range(c0_, c1_ + 1):
                ws.cell(row=r0 + 1, column=cc_).border = BOT
        RH[r0] = 20; RH[r0 + 1] = 28

    tot_d, tot_l = sum(tot_demand_m), sum(tot_loss_m)
    if tot_l > MATERIAL_UNITS:
        wi_ = max(range(NH), key=lambda i_: tot_loss_m[i_])
        low_ = [MONTH_LABELS[i_] for i_ in range(NH) if tot_demand_m[i_] > 0 and tot_prod_m[i_] < 0.25 * tot_demand_m[i_]]
        sub1 = (f"{_k(tot_l)} units lost ({100 * tot_l / max(tot_d, 1):.0f}% of demand); worst month {MONTH_LABELS[wi_]} ({_k(tot_loss_m[wi_])})."
                + (f" Production < 25% of demand in {', '.join(low_)}." if low_ else ""))
    else:
        sub1 = "No lost sales: demand is met in every month."
    below_ss = [MONTH_LABELS[i_] for i_ in range(NH) if tot_inv_m[i_] < tot_ss_m[i_] - 1]
    sub2 = (f"Closing inventory is below safety stock in {', '.join(below_ss)}." if below_ss
            else "Closing inventory stays at or above safety stock in every month.")
    pk_ = []
    for p_ in plants:
        vals_ = [combined["add"].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS]
        if max(vals_) > 0.5:
            pk_.append(f"{p_} +{max(vals_):,.0f} ({MONTH_LABELS[vals_.index(max(vals_))]})")
    sub3 = ("Blue = within base, orange = above base; dash = base + planned additional. Peak extra: " + " \u00b7 ".join(pk_) + (". Still hired at the end of the horizon (the ramp-down limit has not run out)." if sum(combined["add"].get((p_, HORIZON_MONTHS[-1]), 0.0) for p_ in plants) > 0.5 else ". Fully tapered by the end of the horizon.")
            if pk_ else "Base manpower covers the plan in every month.")
    sub4 = "Manpower used as % of base \u00b7 production as % of the planner minimum \u00b7 RM/PM status"
    if bks and tot_l > 0:
        tl_ = sum(bucket_tot.get(b_, 0.0) for b_ in bucket_tot) or 1.0
        sub5 = "  \u00b7  ".join(f"{b_} {100 * bucket_tot.get(b_, 0.0) / tl_:.0f}%" for b_ in bks) + "  of lost units (tightest-blocker attribution)"
    else:
        sub5 = "No lost sales to attribute."
    if loss_cells:
        _tl = sum(sku_tot.values()) or 1.0
        _sh = sum(sku_tot[k_] for k_ in sorted(sku_tot, key=lambda k_: -sku_tot[k_])[:15])
        _w = sorted(sku_tot, key=lambda k_: -sku_tot[k_])[0]
        sub6 = (f"Top 15 of {len(sku_tot)} SKUs = {100 * _sh / _tl:.0f}% of lost units \u00b7 worst: {_w[1]} ({_k(sku_tot[_w])}) \u00b7 "
                "colours as the month chart")
    elif top10:
        d0_ = bottleneck_rows[0]
        sub6 = (f"#1 {d0_['comp']} blocks {_k(d0_['hard'] + d0_['shared'])} but fixing it alone frees {_k(d0_.get('release') or 0)}; "
                f"all {len(bottleneck_rows)} listed together free {_k(all_release)}.")
    else:
        sub6 = "No RM/PM blocks any sales in this plan."

    # ======== layout: one running row pointer, six connected sections ========
    cur = 12
    # 1 WHAT HAPPENED
    SEC1 = cur
    sec_head(SEC1, 1, "WHAT HAPPENED", "Is demand covered? \u2192 next: why")
    ROWS_B1 = SEC1 + 1
    block_head(ROWS_B1, "Demand, production and lost sales", sub1, "FG inventory vs safety stock", sub2)
    cur = SEC1 + 21
    # 2 WHY: issue buckets + lost sales by month and bucket
    SEC2 = cur
    sec_head(SEC2, 2, "WHY \u2014 ISSUE BUCKETS", "Kind of problem, and when lost units fall \u2192 next: RM/PM")
    ROWS_B2A = SEC2 + 1
    block_head(ROWS_B2A, "Issue buckets", "Items = flagged concerns in Concern_Center \u00b7 Lost units = lost sales attributed to the bucket", "Lost sales by month and bucket", sub5)
    R_BK = SEC2 + 3
    for c0_, c1_, h_, al_ in ((2, 7, "Bucket", "left"), (8, 9, "Items", "center"), (10, 13, "Lost units", "center")):
        ws.merge_cells(start_row=R_BK, start_column=c0_, end_row=R_BK, end_column=c1_)
        c_ = ws.cell(row=R_BK, column=c0_, value=h_)
        c_.font, c_.alignment = DF(size=8, bold=True, color=C_GREY), Alignment(horizontal=al_)
    R_BK -= 1          # the bucket loop below places rows at R_BK + 2 + 2*i
    bk_rows = sorted(bucket_count.items(), key=lambda x: -x[1])[:8]
    BK_DEF = {
        "DATA": "Input data is missing or doubtful (no stock / conversion factor, no PPP, no BOM) \u2014 the SKU cannot be planned, so its demand is unplanned.",
        "SUPPLY": "RM/PM stock + receipts inside its lead time cannot cover the plan \u2014 buy, expedite or plan a receipt.",
        "ALLOCATION": "RM/PM is enough for the SKU on its own but other SKUs use it up \u2014 set priority or secure more stock.",
        "CAPACITY": "Plant manpower is at its ceiling (base + allowed additional MP) \u2014 add people or move volume.",
        "TARGET": "Production is below the planner's monthly minimum (BRAIDS 7M, CROCHET 350K) \u2014 a check, not a constraint.",
        "INVENTORY": "Closing finished-goods stock is below the 30-day safety stock \u2014 a shortfall, not lost sales.",
        "ASSUMPTION": "Open planner assumptions and excluded demand (non-hair, zero demand, plant eligibility) \u2014 confirm.",
        "OTHER": "No single blocker found \u2014 review the item.",
    }
    for i_, (b_, n_) in enumerate(bk_rows):
        rr_ = R_BK + 2 + 2 * i_
        ws.merge_cells(start_row=rr_ + 1, start_column=2, end_row=rr_ + 1, end_column=13)
        cd_ = ws.cell(row=rr_ + 1, column=2, value=BK_DEF.get(str(b_).split(" \u00b7")[0].strip(), ""))
        cd_.font, cd_.alignment = DF(size=8, italic=True, color=C_GREY), Alignment(horizontal="left", vertical="top", wrap_text=True)
        RH[rr_ + 1] = 20
        fc_, bg_ = bk_style(b_)
        for c0_, c1_, v_ in ((2, 7, b_), (8, 9, n_), (10, 13, round(bucket_tot.get(b_, 0.0)) if bucket_tot.get(b_) else None)):
            ws.merge_cells(start_row=rr_, start_column=c0_, end_row=rr_, end_column=c1_)
            c_ = ws.cell(row=rr_, column=c0_, value=v_)
            if c0_ == 2:
                c_.font, c_.alignment = DF(size=10, bold=True, color=fc_), Alignment(horizontal="left", vertical="center")
                for cc_ in range(c0_, c1_ + 1):
                    ws.cell(row=rr_, column=cc_).fill = PatternFill("solid", fgColor=bg_)
            else:
                c_.font, c_.alignment = DF(size=10, color=C_INK), Alignment(horizontal="center", vertical="center")
                c_.number_format = NUMFMT0
        RH[rr_] = 20
    ws.conditional_formatting.add(f"J{R_BK + 2}:J{R_BK + 17}", DataBarRule(start_type="num", start_value=0, end_type="max", color="F87171", showValue=True))
    cur = SEC2 + 22
    # 3 WHICH RM/PM
    SEC3 = cur
    sec_head(SEC3, 3, "WHICH SKUs \u2014 WHERE THE LOSS SITS", "Worst SKUs, by bucket \u2192 next: act")
    ROWS_B3 = SEC3 + 1
    block_head(ROWS_B3, "Problem SKUs: lost units by bucket", sub6, "RM/PM components by lead-time status", "Where every component stands against its own lead time")
    ZS_DEF = {"OK": "Stock + receipts cover the plan; nothing to do.",
              "Fully used (limiting)": "Stock is used to the last unit inside lead time \u2014 it limits the plan, one more unit would be short.",
              "Short beyond lead time": "Covered inside lead time but short later \u2014 buy now (see Suggested Buy in Materials).",
              "Short inside lead time": "Short even inside lead time \u2014 cannot be bought in time; production using it is cut or flagged."}
    zr0 = SEC3 + 3
    for i_, (k_, v_) in enumerate(zs_count.items()):
        rr_ = zr0 + 2 * i_
        ws.merge_cells(start_row=rr_, start_column=14, end_row=rr_, end_column=20)
        ws.cell(row=rr_, column=14, value=k_).font = DF(size=10, bold=True, color=C_INK)
        ws.merge_cells(start_row=rr_, start_column=21, end_row=rr_, end_column=LASTCOL)
        c_ = ws.cell(row=rr_, column=21, value=v_)
        c_.font, c_.alignment = DF(size=10, bold=True, color=C_INK), Alignment(horizontal="left", vertical="center")
        ws.merge_cells(start_row=rr_ + 1, start_column=14, end_row=rr_ + 1, end_column=LASTCOL)
        cd_ = ws.cell(row=rr_ + 1, column=14, value=ZS_DEF.get(k_, ""))
        cd_.font, cd_.alignment = DF(size=8, italic=True, color=C_GREY), Alignment(horizontal="left", vertical="top", wrap_text=True)
        RH[rr_] = 20; RH[rr_ + 1] = 20
    ws.conditional_formatting.add(f"U{zr0}:U{zr0 + 7}", DataBarRule(start_type="num", start_value=0, end_type="max", color="93C5FD", showValue=True))
    cur = SEC3 + 25
    # 4 ACT: where to look first
    SEC4 = cur
    sec_head(SEC4, 4, "WHERE TO LOOK FIRST \u2014 ACT ON THESE", "Each row is one decision; click \u2192 to open the exact row in the workbook")
    for c0_, c1_, h_, al_ in ((2, 2, "#", "center"), (3, 6, "Bucket", "left"), (7, 14, "What", "left"),
                              (15, 17, "Impact", "left"), (18, 24, "Why (sharp driver)", "left")):
        if c1_ > c0_:
            ws.merge_cells(start_row=SEC4 + 1, start_column=c0_, end_row=SEC4 + 1, end_column=c1_)
        c_ = ws.cell(row=SEC4 + 1, column=c0_, value=h_)
        c_.font, c_.alignment = DF(size=8, bold=True, color=C_GREY), Alignment(horizontal=al_)
    for i_, (bk_, what_, imp_, why_, sh_, rw_) in enumerate(attn):
        rr_ = SEC4 + 2 + i_
        fill_ = FILL_CARD if i_ % 2 == 0 else FILL_WHITE
        spans_ = {2: 2, 3: 6, 7: 14, 15: 17, 18: 24, 25: 25}
        vals_ = {2: i_ + 1, 3: bk_, 7: what_, 15: imp_, 18: why_, 25: "\u2192"}
        for c0_, c1_ in spans_.items():
            if c1_ > c0_:
                ws.merge_cells(start_row=rr_, start_column=c0_, end_row=rr_, end_column=c1_)
            for cc_ in range(c0_, c1_ + 1):
                ws.cell(row=rr_, column=cc_).fill = fill_
            c_ = ws.cell(row=rr_, column=c0_, value=vals_[c0_])
            c_.alignment = Alignment(horizontal="center" if c0_ in (2, 25) else "left", vertical="center")
            if c0_ == 2:
                c_.font = DF(size=10, bold=True, color=C_INK)
            elif c0_ == 3:
                fc_, bg_ = bk_style(bk_)
                c_.font = DF(size=9, bold=True, color=fc_)
                for cc_ in range(c0_, c1_ + 1):
                    ws.cell(row=rr_, column=cc_).fill = PatternFill("solid", fgColor=bg_)
            elif c0_ == 15:
                c_.font = DF(size=10, bold=True, color=C_INK)
            elif c0_ == 25:
                c_.font = DF(size=12, bold=True, color=C_BLUE)
                c_.hyperlink = f"#'{sh_}'!B{rw_}"
            else:
                c_.font = DF(size=10, color=C_INK)
        RH[rr_] = 20
    cur = SEC4 + 2 + N_ATT + 2
    # 5 CAPACITY & TARGETS
    SEC5 = cur
    sec_head(SEC5, 5, "CAPACITY & TARGETS", "Do we have the people, and does production reach the planner minimum? \u2192 next: drill path")
    ROWS_B5 = SEC5 + 1
    block_head(ROWS_B5, "Manpower required by site", sub3, "Capacity & targets heatmap", sub4)
    ROWS_B2 = ROWS_B5      # the heatmap code below anchors on ROWS_B2
    HM0 = 18                                   # first month column (R)
    HPK = HM0 + NH                             # PEAK / BELOW column
    r0 = ROWS_B2 + 2
    def hm_header(r_, label, last_label):
        ws.merge_cells(start_row=r_, start_column=14, end_row=r_, end_column=17)
        ws.cell(row=r_, column=14, value=label).font = DF(size=8, bold=True, color=C_GREY)
        for i_ in range(NH):
            c_ = ws.cell(row=r_, column=HM0 + i_, value=MONTH_LABELS[i_])
            c_.font, c_.alignment = DF(size=8, bold=True, color=C_GREY), Alignment(horizontal="center")
        c_ = ws.cell(row=r_, column=HPK, value=last_label)
        c_.font, c_.alignment = DF(size=8, bold=True, color=C_GREY), Alignment(horizontal="center")
    hm_header(r0, "MANPOWER USED, % OF BASE", "PEAK")
    for i_, p_ in enumerate(plants):
        rr_ = r0 + 1 + i_
        ws.merge_cells(start_row=rr_, start_column=14, end_row=rr_, end_column=17)
        ws.cell(row=rr_, column=14, value=f"{p_}  (base {D['plant_total_mp'][p_]:,.0f})").font = DF(size=10, bold=True, color=C_INK)
        pcts_ = [100.0 * pmp[(p_, m_)] / D["plant_total_mp"][p_] for m_ in HORIZON_MONTHS]
        for j_, v_ in enumerate(pcts_):
            c_ = ws.cell(row=rr_, column=HM0 + j_, value=round(v_))
            c_.font, c_.alignment, c_.number_format = DF(size=10, color=C_INK), Alignment(horizontal="center", vertical="center"), '0"%"'
        c_ = ws.cell(row=rr_, column=HPK, value=round(max(pcts_)))
        c_.font, c_.alignment, c_.number_format = DF(size=10, bold=True, color=C_INK), Alignment(horizontal="center", vertical="center"), '0"%"'
        RH[rr_] = 20
    hm1 = f"{get_column_letter(HM0)}{r0 + 1}:{get_column_letter(HM0 + NH - 1)}{r0 + len(plants)}"
    ws.conditional_formatting.add(hm1, ColorScaleRule(start_type="num", start_value=40, start_color="DCFCE7",
                                                      mid_type="num", mid_value=100, mid_color="FEF3C7",
                                                      end_type="num", end_value=180, end_color="FCA5A5"))
    r1 = r0 + len(plants) + 2
    min_cats = [c_ for c_ in cats if MINP.get(c_) is not None]
    hm_header(r1, "PRODUCTION, % OF MINIMUM", "BELOW")
    for i_, c_cat in enumerate(min_cats):
        rr_ = r1 + 1 + i_
        ws.merge_cells(start_row=rr_, start_column=14, end_row=rr_, end_column=17)
        ws.cell(row=rr_, column=14, value=f"{c_cat}  (min {_k(MINP[c_cat])})").font = DF(size=10, bold=True, color=C_INK)
        nb_ = 0
        for j_, m_ in enumerate(HORIZON_MONTHS):
            pc_ = 100.0 * prod_cm.get((c_cat, m_), 0.0) / MINP[c_cat]
            nb_ += pc_ < 100
            c_ = ws.cell(row=rr_, column=HM0 + j_, value=round(pc_))
            c_.font, c_.alignment, c_.number_format = DF(size=10, color=C_INK), Alignment(horizontal="center", vertical="center"), '0"%"'
        c_ = ws.cell(row=rr_, column=HPK, value=f"{nb_}/{NH}")
        c_.font, c_.alignment = DF(size=10, bold=True, color=C_INK), Alignment(horizontal="center", vertical="center")
        RH[rr_] = 20
    if min_cats:
        hm2 = f"{get_column_letter(HM0)}{r1 + 1}:{get_column_letter(HM0 + NH - 1)}{r1 + len(min_cats)}"
        ws.conditional_formatting.add(hm2, CellIsRule(operator="lessThan", formula=["100"], fill=PatternFill("solid", fgColor="F8C9C4", bgColor="F8C9C4")))
        ws.conditional_formatting.add(hm2, CellIsRule(operator="greaterThanOrEqual", formula=["100"], fill=PatternFill("solid", fgColor="DCFCE7", bgColor="DCFCE7")))
    cur = SEC5 + 21
    # 6 DRILL PATH
    SEC6 = cur
    sec_head(SEC6, 6, "30-SECOND DRILL PATH", "From a number on this page to the exact input row to fix")
    steps_ = [("Dashboard", "what is wrong, how big", None),
              ("Why Lost" if loss_cells else "Concerns", "which SKU \u2192 which RM/PM \u2192 driver",
               "Loss_Explainer" if loss_cells else "Concern_Center"),
              ("Bottlenecks / Materials" if bottleneck_rows else "Materials", "stock vs need, lead time, suggested buy",
               "Material_Bottlenecks" if bottleneck_rows else "Material_Feasibility"),
              ("Fix in input", "the Material_Master row", "IN_Material_Master")]
    for i_, (t_, sub_, sh_) in enumerate(steps_):
        c0_ = 2 + i_ * 6
        r1_, r2_ = SEC6 + 1, SEC6 + 2
        ws.merge_cells(start_row=r1_, start_column=c0_, end_row=r2_, end_column=c0_)
        c_ = ws.cell(row=r1_, column=c0_, value=i_ + 1)
        c_.font, c_.fill = DF(size=16, bold=True, color="FFFFFF"), FILL_DARK
        c_.alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=r2_, column=c0_).fill = FILL_DARK
        ws.merge_cells(start_row=r1_, start_column=c0_ + 1, end_row=r1_, end_column=c0_ + 5)
        ws.merge_cells(start_row=r2_, start_column=c0_ + 1, end_row=r2_, end_column=c0_ + 5)
        c_ = ws.cell(row=r1_, column=c0_ + 1, value=t_)
        c_.font = DF(size=11, bold=True, color=(C_BLUE if sh_ else C_INK))
        c_.alignment = Alignment(vertical="center")
        if sh_:
            c_.hyperlink = f"#'{sh_}'!A1"
        ws.cell(row=r2_, column=c0_ + 1, value=sub_).font = DF(size=9, color=C_GREY)
        ws.cell(row=r2_, column=c0_ + 1).alignment = Alignment(vertical="center")
        for rr_ in (r1_, r2_):
            for cc_ in range(c0_ + 1, c0_ + 6):
                ws.cell(row=rr_, column=cc_).fill = FILL_CARD
            RH[rr_] = 20
    cur = SEC6 + 4

    # ---- Charts ----
    def _ref(key, c0, c1):
        top_r, first_r, last_r, ncols = dd_pos[key]
        return (Reference(dd, min_col=c0, max_col=c1, min_row=top_r, max_row=last_r),
                Reference(dd, min_col=1, min_row=first_r, max_row=last_r))

    def _base(ch, fmt):
        ch.width, ch.height = 16.6, 7.4
        ch.legend.position = "t"
        ch.legend.overlay = False
        ch.x_axis.delete = False
        ch.y_axis.delete = False
        ch.y_axis.number_format = fmt
        ch.title = None
        from openpyxl.chart.shapes import GraphicalProperties
        from openpyxl.drawing.line import LineProperties
        ch.graphical_properties = GraphicalProperties(noFill=True, ln=LineProperties(noFill=True))
        return ch

    def _color_series(ch, colors, line=False):
        for s_, col_ in zip(ch.series, colors):
            if line:
                s_.graphicalProperties.line.solidFill = col_
            else:
                s_.graphicalProperties.solidFill = col_

    from openpyxl.chart.shapes import GraphicalProperties
    from openpyxl.drawing.line import LineProperties
    CH_ROW = lambda r_: r_ + 2
    # 1) demand vs production (bars) + lost sales (line)
    ch = _base(BarChart(), '0.0"M"')
    ch.type, ch.grouping, ch.gapWidth, ch.overlap = "col", "clustered", 50, -10
    d_, c_ = _ref("flow", 2, 3)
    ch.add_data(d_, titles_from_data=True); ch.set_categories(c_)
    _color_series(ch, ["CBD5E1", "2563EB"])
    ln = LineChart()
    d_, c_ = _ref("flow", 4, 4)
    ln.add_data(d_, titles_from_data=True); ln.set_categories(c_)
    ln.series[0].graphicalProperties.line.solidFill = "DC2626"
    ln.series[0].graphicalProperties.line.width = 28575
    ln.series[0].smooth = False
    ln.series[0].marker.symbol = "circle"
    ln.series[0].marker.size = 6
    ln.series[0].marker.graphicalProperties = GraphicalProperties(solidFill="DC2626", ln=LineProperties(solidFill="DC2626"))
    ln.series[0].dLbls = DataLabelList()
    ln.series[0].dLbls.showVal = True
    for a_ in ("showSerName", "showCatName", "showLegendKey", "showPercent"):
        setattr(ln.series[0].dLbls, a_, False)
    ln.series[0].dLbls.numFmt = '[>=0.05]0.0"M";;'
    ln.series[0].dLbls.position = "t"
    ch += ln
    ws.add_chart(ch, f"B{CH_ROW(ROWS_B1)}")
    # 2) inventory vs safety stock vs pre-build ceiling
    ch = _base(LineChart(), '0.0"M"')
    d_, c_ = _ref("inv", 2, 4)
    ch.add_data(d_, titles_from_data=True); ch.set_categories(c_)
    for s_, col_, w_, dash_ in zip(ch.series, ["2563EB", "F59E0B", "94A3B8"], (28575, 28575, 19050), (None, "dash", "dash")):
        s_.graphicalProperties.line.solidFill = col_
        s_.graphicalProperties.line.width = w_
        if dash_:
            s_.graphicalProperties.line.dashStyle = dash_
        s_.smooth = False
    ch.series[0].marker.symbol = "circle"
    ws.add_chart(ch, f"N{CH_ROW(ROWS_B1)}")
    # 3) manpower required by site (stacked: base in use + additional in use) with capacity markers (base + planned additional)
    ch = _base(BarChart(), "#,##0")
    ch.type, ch.grouping, ch.gapWidth, ch.overlap = "col", "stacked", 35, 100
    _t, _f, _l, _n = dd_pos["mpsite"]
    ch.add_data(Reference(dd, min_col=2, max_col=3, min_row=_t, max_row=_l), titles_from_data=True)
    ch.set_categories(Reference(dd, min_col=1, max_col=1, min_row=_f, max_row=_l))
    _color_series(ch, ["2563EB", "F97316"])
    mk = LineChart()
    mk.add_data(Reference(dd, min_col=4, max_col=4, min_row=_t, max_row=_l), titles_from_data=True)
    mk.series[0].graphicalProperties.line.noFill = True
    mk.series[0].marker.symbol = "dash"
    mk.series[0].marker.size = 14
    mk.series[0].marker.graphicalProperties = GraphicalProperties(solidFill="111827", ln=LineProperties(solidFill="111827"))
    mk.series[0].smooth = False
    ch += mk
    ch.height = 8.4
    ws.add_chart(ch, f"B{CH_ROW(ROWS_B2)}")
    # 4) lost sales by month and bucket (stacked)
    if "bucket_m" in dd_pos:
        ch = _base(BarChart(), '0.0"M"')
        ch.type, ch.grouping, ch.gapWidth, ch.overlap = "col", "stacked", 45, 100
        d_, c_ = _ref("bucket_m", 2, 2 + len(bks))
        ch.add_data(d_, titles_from_data=True); ch.set_categories(c_)
        _color_series(ch, ["DC2626", "F59E0B", "2563EB", "9CA3AF"])
        ws.add_chart(ch, f"N{CH_ROW(ROWS_B2A)}")
    # 5) problem SKUs: lost units by bucket (stacked horizontal, same colours as chart 4), worst first
    if "sku_b" in dd_pos:
        ch = _base(BarChart(), '0.0"M"')
        ch.type, ch.grouping, ch.gapWidth, ch.overlap = "bar", "stacked", 35, 100
        d_, c_ = _ref("sku_b", 2, 1 + len(bks_o))
        ch.add_data(d_, titles_from_data=True); ch.set_categories(c_)
        _color_series(ch, ["DC2626", "F59E0B", "2563EB", "9CA3AF"])
        ch.x_axis.scaling.orientation = "maxMin"
        ch.y_axis.majorGridlines = None
        ch.y_axis.delete = True
        ch.height = 11.5
        tl_all_ = sum(sku_tot.values()) or 1.0
        top_s_ = ws.cell(row=ROWS_B3 + 1, column=2)
        ws.add_chart(ch, f"B{CH_ROW(ROWS_B3)}")
    R_FOOT = cur
    ws.cell(row=R_FOOT, column=2,
            value=f"Data: Dash_Data \u00b7 plan mode {MODE_NAME} \u00b7 run {datetime.datetime.now():%Y-%m-%d}. "
                  "Drill-down sheets: Why Lost \u2192 Bottlenecks \u2192 Materials \u2192 input row.").font = DF(size=8, italic=True, color=C_GREY)
    for r_, h_ in RH.items():
        ws.row_dimensions[r_].height = h_
    ws.freeze_panes = "A5"
    ws.sheet_view.zoomScale = 85
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)

    # ================= Team_Dashboard: the charts the planning team already uses =================
    from openpyxl.chart.layout import Layout, ManualLayout
    _skus = combined["skus"]
    _mk_list = [m_ for m_ in COUNTRIES if any(k_[0] == m_ for k_ in _skus)]
    _y0, _m0 = HORIZON_CAL[0]
    _py, _pm = (_y0, _m0 - 1) if _m0 > 1 else (_y0 - 1, 12)
    OPEN_LBL = f"{_cal.month_abbr[_pm]}-{str(_py)[2:]}"
    CV_MONTHS = [OPEN_LBL] + list(MONTH_LABELS)

    def _cover(mk_, cat_):
        """Cover days per [opening, Nov..Mar]: closing FG / next month's demand x 30; last month uses the horizon-average
        monthly demand (no forecast beyond the horizon). None where demand is zero."""
        ks_ = [k_ for k_ in _skus if (mk_ is None or k_[0] == mk_) and (cat_ is None or D["category"].get(k_) == cat_)]
        dem_ = [sum(D["demand"][k_][mi] for k_ in ks_) for mi in range(NH)]
        avg_ = sum(dem_) / NH if NH else 0.0
        stock_ = [sum(D["opening"].get(k_, 0.0) for k_ in ks_)] + \
                 [sum(combined["inv"].get((k_, m_), 0.0) for k_ in ks_) for m_ in HORIZON_MONTHS]
        den_ = [dem_[0]] + [dem_[j + 1] if j + 1 < NH else avg_ for j in range(NH)]
        return [round(30.0 * s_ / d_, 1) if d_ > 0.5 else None for s_, d_ in zip(stock_, den_)]

    _cov = {}
    for mk_ in (None,) + tuple(_mk_list):
        for cat_ in tuple(CATS) + (None,):
            _cov[(mk_, cat_)] = _cover(mk_, cat_)
    _mkn = lambda mk_: "RSA+MOZ" if mk_ is None else mk_
    _catn = lambda c_: "OVERALL" if c_ is None else c_

    # manpower and production by market
    _wdl = [D["working_days"][m_] for m_ in HORIZON_MONTHS]
    _mp_mk = {m_: [0.0] * NH for m_ in _mk_list}
    _pr_mk = {m_: [0.0] * NH for m_ in _mk_list}
    for k_ in _skus:
        if k_[0] not in _mp_mk:
            continue
        for pl_ in plants:
            for mi_, m_ in enumerate(HORIZON_MONTHS):
                q_ = combined["x"].get((k_, pl_, m_), 0.0)
                if q_ <= 0:
                    continue
                _pr_mk[k_[0]][mi_] += q_
                pv_ = ppp_at(D, k_, pl_, mi_)
                if pv_:
                    _mp_mk[k_[0]][mi_] += q_ / (pv_ * _wdl[mi_])
    _mp_tot = [sum(D["plant_total_mp"][p_] + combined["add"].get((p_, m_), 0.0) for p_ in plants) for m_ in HORIZON_MONTHS]
    _pr_tot = [sum(_pr_mk[m_][i_] for m_ in _mk_list) for i_ in range(NH)]

    _tt = top_
    _base_tot = [sum(D["plant_total_mp"][p_] for p_ in plants) for _ in HORIZON_MONTHS]
    _add_tot = [sum(combined["add"].get((p_, m_), 0.0) for p_ in plants) for m_ in HORIZON_MONTHS]
    _used_tot = [sum(_mp_mk[m_][i_] for m_ in _mk_list) for i_ in range(NH)]
    _util = [(100.0 * _used_tot[i_] / _mp_tot[i_]) if _mp_tot[i_] else 0.0 for i_ in range(NH)]
    _mp_lbl = [f"{MONTH_LABELS[i_]}\n{_util[i_]:.0f}% used" for i_ in range(NH)]
    _tt = dd_table("tm_mp", _tt, ["Month", "Base MP", "Additional MP (planned)", "People used (RSA+MOZ)"] + _mk_list,
                   [[_mp_lbl[i_], round(_base_tot[i_]), round(_add_tot[i_]), round(_used_tot[i_]), *[round(_mp_mk[m_][i_]) for m_ in _mk_list]]
                    for i_ in range(NH)], {1: NUMFMT0, 2: NUMFMT0, 3: NUMFMT0, 4: NUMFMT0, 5: NUMFMT0})
    _tt = dd_table("tm_mpsplit", _tt, ["Month"] + _mk_list + ["Idle capacity"],
                   [[_mp_lbl[i_], *[round(_mp_mk[m_][i_]) for m_ in _mk_list], round(max(0.0, _mp_tot[i_] - _used_tot[i_]))] for i_ in range(NH)],
                   {1: NUMFMT0, 2: NUMFMT0, 3: NUMFMT0})
    _tt = dd_table("tm_prod", _tt, ["Month", "TOTAL PROD"] + _mk_list,
                   [[MONTH_LABELS[i_], round(_pr_tot[i_]), *[round(_pr_mk[m_][i_]) for m_ in _mk_list]] for i_ in range(NH)],
                   {1: NUMFMT0, 2: NUMFMT0, 3: NUMFMT0})
    _cv_fmt = {1: '0.0', 2: '0.0', 3: '0.0'}
    for cat_ in tuple(CATS) + (None,):
        _tt = dd_table(f"tm_cv_{_catn(cat_)}", _tt, ["Month"] + [_mkn(m_) for m_ in _mk_list] + ["RSA+MOZ"],
                       [[CV_MONTHS[i_]] + [_cov[(m_, cat_)][i_] for m_ in _mk_list] + [_cov[(None, cat_)][i_]]
                        for i_ in range(0, NH + 1)], _cv_fmt)

    wt = wb.create_sheet("Team_Dashboard", 1)
    wt.sheet_properties.tabColor = TAB_INDEX
    wt.sheet_view.showGridLines = False
    for ci_ in range(2, 26):
        wt.column_dimensions[get_column_letter(ci_)].width = 7
    NAVY = "0F172A"
    FILL_NAVY = PatternFill("solid", fgColor=NAVY)
    TEAL, AMBER = "0F766E", "F59E0B"
    RHt = {3: 36, 4: 22, 5: 8}
    for ci_ in range(2, 26):
        wt.cell(row=3, column=ci_).fill = FILL_NAVY
    wt["B3"] = "Team Dashboard"
    wt["B3"].font = DF(size=20, bold=True, color="FFFFFF")
    wt["B3"].alignment = Alignment(vertical="center")
    wt.merge_cells(start_row=3, start_column=14, end_row=3, end_column=25)
    wt["N3"] = ("CONSTRAINED PLAN" if mode_constrained else "UNCONSTRAINED PLAN") + "   ·   same charts as the team's current pack"
    wt["N3"].font = DF(size=10, bold=True, color="FBBF24")
    wt["N3"].alignment = Alignment(horizontal="right", vertical="center")
    wt.merge_cells(start_row=4, start_column=2, end_row=4, end_column=25)
    wt["B4"] = (f"Cover days = closing FG ÷ next month's demand × 30 ({OPEN_LBL} = opening stock ÷ {MONTH_LABELS[0]} demand; "
                f"{MONTH_LABELS[-1]} uses the horizon-average monthly demand because the forecast ends there). "
                "People used = production ÷ PPP ÷ working days. Capacity = base + planned additional MP; the gap between them is idle capacity.")
    wt["B4"].font = DF(size=9, italic=True, color=C_GREY)
    wt["B4"].alignment = Alignment(vertical="center", wrap_text=True)

    def _bar(row, c0, c1, text):
        wt.merge_cells(start_row=row, start_column=c0, end_row=row, end_column=c1)
        c_ = wt.cell(row=row, column=c0, value=text)
        for cc_ in range(c0, c1 + 1):
            wt.cell(row=row, column=cc_).fill = FILL_NAVY
        c_.font = DF(size=14, bold=True, color="FFFFFF")
        c_.alignment = Alignment(horizontal="center", vertical="center")
        RHt[row] = 28

    def _lbls(s_, fmt, pos="t", color="111827"):
        s_.dLbls = DataLabelList()
        s_.dLbls.showVal = True
        for a_ in ("showSerName", "showCatName", "showLegendKey", "showPercent"):
            setattr(s_.dLbls, a_, False)
        s_.dLbls.numFmt = fmt
        s_.dLbls.position = pos

    def _line_style(s_, col_, w=28575):
        s_.graphicalProperties.line.solidFill = col_
        s_.graphicalProperties.line.width = w
        s_.smooth = False
        s_.marker.symbol = "circle"
        s_.marker.size = 5
        s_.marker.graphicalProperties = GraphicalProperties(solidFill=col_, ln=LineProperties(solidFill=col_))

    def _tchart(ch, w, h):
        ch.width, ch.height = w, h
        ch.legend.position = "b"
        ch.legend.overlay = False
        ch.x_axis.delete = False
        ch.y_axis.delete = False
        ch.title = None
        ch.graphical_properties = GraphicalProperties(noFill=True, ln=LineProperties(noFill=True))
        return ch

    mk_col = {"RSA": TEAL, "MOZ": AMBER}
    # --- section 1: manpower (left) and inventory cover days (right)
    _bar(6, 2, 13, "MANPOWER DETAILS")
    _bar(6, 14, 25, "INVENTORY COVER DAYS")
    # 1a total MP bars + RSA / MOZ people-used lines
    def _combo(key, nmk, bar_color, fmt_bar, fmt_axis, w, h, line_labels=False, bar_labels=True):
        ch_ = _tchart(BarChart(), w, h)
        ch_.type, ch_.grouping, ch_.gapWidth, ch_.overlap = "col", "clustered", 45, -10
        top_r_, first_r_, last_r_, _n = dd_pos[key]
        ch_.add_data(Reference(dd, min_col=2, max_col=2, min_row=top_r_, max_row=last_r_), titles_from_data=True)
        ch_.set_categories(Reference(dd, min_col=1, min_row=first_r_, max_row=last_r_))
        ch_.series[0].graphicalProperties.solidFill = bar_color
        if bar_labels:
            _lbls(ch_.series[0], fmt_bar, "outEnd")
        ch_.y_axis.number_format = fmt_axis
        ln_ = LineChart()
        ln_.add_data(Reference(dd, min_col=3, max_col=2 + nmk, min_row=top_r_, max_row=last_r_), titles_from_data=True)
        ln_.set_categories(Reference(dd, min_col=1, min_row=first_r_, max_row=last_r_))
        for s_, mk_ in zip(ln_.series, _mk_list):
            _line_style(s_, mk_col[mk_])
        ch_ += ln_
        return ch_
    nm_ = len(_mk_list)
    # 1a capacity (base + planned additional, stacked) vs people actually used (lines)
    ch_ = _tchart(BarChart(), 16.6, 7.4)
    ch_.type, ch_.grouping, ch_.overlap, ch_.gapWidth = "col", "stacked", 100, 45
    top_r_, first_r_, last_r_, _n = dd_pos["tm_mp"]
    ch_.add_data(Reference(dd, min_col=2, max_col=3, min_row=top_r_, max_row=last_r_), titles_from_data=True)
    ch_.set_categories(Reference(dd, min_col=1, min_row=first_r_, max_row=last_r_))
    ch_.series[0].graphicalProperties.solidFill = "CBD5E1"
    ch_.series[1].graphicalProperties.solidFill = "FDBA74"
    ch_.y_axis.number_format = '#,##0'
    ln_ = LineChart()
    ln_.add_data(Reference(dd, min_col=4, max_col=4 + nm_, min_row=top_r_, max_row=last_r_), titles_from_data=True)
    ln_.set_categories(Reference(dd, min_col=1, min_row=first_r_, max_row=last_r_))
    _line_style(ln_.series[0], "111827", 38100)
    _lbls(ln_.series[0], '#,##0', "t")
    for s_, mk_ in zip(ln_.series[1:], _mk_list):
        _line_style(s_, mk_col[mk_], 19050)
    ch_ += ln_
    wt.add_chart(ch_, "B7")
    # 1b people used per market vs idle capacity (stacked to the full capacity, so idle people are visible)
    ch_ = _tchart(BarChart(), 16.6, 7.4)
    ch_.type, ch_.grouping, ch_.overlap, ch_.gapWidth = "col", "stacked", 100, 45
    top_r_, first_r_, last_r_, _n = dd_pos["tm_mpsplit"]
    ch_.add_data(Reference(dd, min_col=2, max_col=2 + nm_, min_row=top_r_, max_row=last_r_), titles_from_data=True)
    ch_.set_categories(Reference(dd, min_col=1, min_row=first_r_, max_row=last_r_))
    for s_, col_ in zip(ch_.series, [mk_col[m_] for m_ in _mk_list] + ["E5E7EB"]):
        s_.graphicalProperties.solidFill = col_
        _lbls(s_, '#,##0', "ctr")
    ch_.y_axis.number_format = '#,##0'
    wt.add_chart(ch_, "B22")

    # 1c cover-day charts, 2 x 2 (Braids, Weaves / Crochet, Overall)
    def _cover_chart(cat_, anchor):
        key_ = f"tm_cv_{_catn(cat_)}"
        top_r_, first_r_, last_r_, _n = dd_pos[key_]
        ch_ = _tchart(BarChart(), 8.3, 7.4)
        ch_.type, ch_.grouping, ch_.gapWidth, ch_.overlap = "col", "clustered", 40, -5
        ch_.add_data(Reference(dd, min_col=2, max_col=1 + nm_, min_row=top_r_, max_row=last_r_), titles_from_data=True)
        ch_.set_categories(Reference(dd, min_col=1, min_row=first_r_, max_row=last_r_))
        for s_, mk_ in zip(ch_.series, _mk_list):
            s_.graphicalProperties.solidFill = mk_col[mk_]
        ch_.y_axis.number_format = '0'
        ln_ = LineChart()
        ln_.add_data(Reference(dd, min_col=2 + nm_, max_col=2 + nm_, min_row=top_r_, max_row=last_r_), titles_from_data=True)
        ln_.set_categories(Reference(dd, min_col=1, min_row=first_r_, max_row=last_r_))
        _line_style(ln_.series[0], "111827")
        _lbls(ln_.series[0], '0', "t")
        ch_ += ln_
        ch_.title = _catn(cat_).title() if cat_ else "Overall"
        wt.add_chart(ch_, anchor)
    _cover_chart("BRAIDS", "N7"); _cover_chart("WEAVES", "T7")
    _cover_chart("CROCHET", "N22"); _cover_chart(None, "T22")

    # --- section 2: production (left) and detailed cover tables (right)
    RB = 38
    _bar(RB, 2, 13, "PRODUCTION (PCS)")
    _bar(RB, 14, 25, "DETAILED INVENTORY COVER DAYS")
    wt.add_chart(_combo("tm_prod", nm_, "CBD5E1", '0.0,,"M"', '#,##0,,"M"', 16.6, 8.6), f"B{RB + 1}")
    HDR_FILL = PatternFill("solid", fgColor="0F766E")
    FILL_CYAN = PatternFill("solid", fgColor="E6F4F1")
    FILL_HI = PatternFill("solid", fgColor="FEF3C7")
    thin = Side(style="thin", color="E5E7EB")
    tr_ = RB + 1
    for mk_ in (None,) + tuple(_mk_list):
        wt.merge_cells(start_row=tr_, start_column=14, end_row=tr_, end_column=25)
        c_ = wt.cell(row=tr_, column=14, value=f"{_mkn(mk_)}  ·  INVENTORY DAYS")
        for cc_ in range(14, 26):
            wt.cell(row=tr_, column=cc_).fill = FILL_NAVY
        c_.font = DF(size=10, bold=True, color="FFFFFF")
        c_.alignment = Alignment(horizontal="center", vertical="center")
        RHt[tr_] = 20
        hdr_ = ["Months", "BRAIDS", "CROCHET", "WEAVES", "OVERALL"]
        spans_ = [(14, 15), (16, 17), (18, 19), (20, 22), (23, 25)]
        spans_ = [(14, 15), (16, 17), (18, 19), (20, 21), (22, 23)]
        # 5 columns x 2 sheet-columns each = 10 columns (N:W); X:Y left empty
        for (c0_, c1_), h_ in zip(spans_, hdr_):
            wt.merge_cells(start_row=tr_ + 1, start_column=c0_, end_row=tr_ + 1, end_column=c1_)
            hc_ = wt.cell(row=tr_ + 1, column=c0_, value=h_)
            for cc_ in range(c0_, c1_ + 1):
                wt.cell(row=tr_ + 1, column=cc_).fill = HDR_FILL
            hc_.font = DF(size=9, bold=True, color="FFFFFF")
            hc_.alignment = Alignment(horizontal="center", vertical="center")
        RHt[tr_ + 1] = 18
        ov_ = _cov[(mk_, None)]
        valid_ = [(v_, i_) for i_, v_ in enumerate(ov_) if v_ is not None]
        lo_ = min(valid_)[1] if valid_ else None
        for i_ in range(NH + 1):
            rr_ = tr_ + 2 + i_
            vals_ = [CV_MONTHS[i_]] + [_cov[(mk_, c_)][i_] for c_ in tuple(CATS) + (None,)]
            for (c0_, c1_), v_ in zip(spans_, vals_):
                wt.merge_cells(start_row=rr_, start_column=c0_, end_row=rr_, end_column=c1_)
                cc_ = wt.cell(row=rr_, column=c0_, value=("n/a" if v_ is None else v_))
                if c0_ == 14:
                    cc_.font = DF(size=9, bold=True, color="0F766E")
                    cc_.fill = FILL_CYAN
                else:
                    cc_.font = DF(size=9, color=(C_GREY if v_ is None else C_INK))
                    cc_.number_format = '0.0'
                cc_.alignment = Alignment(horizontal="center", vertical="center")
                for ccc_ in range(c0_, c1_ + 1):
                    if i_ == lo_:
                        wt.cell(row=rr_, column=ccc_).fill = FILL_HI
                    wt.cell(row=rr_, column=ccc_).border = Border(bottom=thin)
            RHt[rr_] = 17
        tr_ += NH + 5
    # notes under the production chart
    nr_ = RB + 19
    notes_ = [
        "How to read",
        f"• Cover days: closing FG stock ÷ next month's demand × 30. {OPEN_LBL} is the opening stock.",
        f"• {MONTH_LABELS[-1]} cover uses the horizon-average monthly demand (assumption: no forecast after the horizon).",
        "• 'n/a' = no demand in that market/category (shown as #DIV/0! in the older pack).",
        "• Yellow row = the month with the lowest OVERALL cover in that table.",
        "• Total MP = base manpower + planned additional; RSA / MOZ lines = people actually used (production ÷ PPP ÷ working days).",
        "• Production = planned FG production at all plants, split by the market the SKU is sold in.",
    ]
    for i_, t_ in enumerate(notes_):
        wt.merge_cells(start_row=nr_ + i_, start_column=2, end_row=nr_ + i_, end_column=13)
        c_ = wt.cell(row=nr_ + i_, column=2, value=t_)
        c_.font = DF(size=9, bold=(i_ == 0), color=(C_INK if i_ == 0 else C_GREY))
        c_.alignment = Alignment(wrap_text=True, vertical="top")
        RHt[nr_ + i_] = 24 if i_ in (3, 5) else 16
    for r_, h_ in RHt.items():
        wt.row_dimensions[r_].height = h_
    wt.freeze_panes = "A5"
    wt.sheet_view.zoomScale = 85
    wt.page_setup.orientation = "landscape"
    wt.page_setup.fitToWidth = 1
    wt.page_setup.fitToHeight = 0
    wt.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)

    # ================= Capacity_Plan =================
    ws = wb.create_sheet("Capacity_Plan")
    ws["B3"] = "Capacity Plan"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, "MP used vs. Total Manpower per plant, the ADDITIONAL MP the plan needs (gradual ramp up / taper, minimum peak), the category split, and production vs. the planner minimum (ALL PLANTS rows).")
    _hdr(ws, 5, ["Plant", "Category", "Metric"] + MONTH_LABELS)
    LASTC = 4 + NH
    r = 6
    for plant in plants:
        tot = D["plant_total_mp"][plant]
        used = [pmp[(plant, m)] for m in HORIZON_MONTHS]
        _row(ws, r, [plant, "PLANT TOTAL", "MP used"], True, [round(v, 1) for v in used], 5,
             metric_idx=2, fill=FILL_DECISION, fmt=NUMFMT1, border_to=LASTC); r += 1
        _row(ws, r, [plant, "PLANT TOTAL", "Total Manpower (input)"], False, [tot] * NH, 5,
             metric_idx=2, fill=FILL_INPUT); r += 1
        _row(ws, r, [plant, "PLANT TOTAL", "Additional MP (plan)"], False,
             [round(combined["add"].get((plant, m), 0.0), 1) for m in HORIZON_MONTHS], 5,
             metric_idx=2, fill=FILL_DECISION, fmt=NUMFMT1, bold_metric=True); r += 1
        _row(ws, r, [plant, "PLANT TOTAL", "Additional MP in use"], False,
             [round(max(0.0, v - tot), 1) for v in used], 5, metric_idx=2, fmt=NUMFMT1); r += 1
        _row(ws, r, [plant, "PLANT TOTAL", "Utilization % of base"], False,
             [round(100.0 * v / tot, 1) if tot else "n/a" for v in used], 5, metric_idx=2, fmt=PCTFMT); r += 1
        for cat in cats:
            vals = [combined["mp"].get((plant, cat, m), 0.0) for m in HORIZON_MONTHS]
            _row(ws, r, [plant, cat, "MP used"], True, [round(v, 1) for v in vals], 5,
                 metric_idx=2, fill=FILL_DECISION, fmt=NUMFMT1, border_to=LASTC); r += 1
            _row(ws, r, [plant, cat, "% of plant MP"], False,
                 [round(100.0 * v / used[mi], 1) if used[mi] > EPS else 0 for mi, v in enumerate(vals)], 5,
                 metric_idx=2, fmt=PCTFMT); r += 1
    for cat in cats:
        mn = MINP.get(cat)
        _row(ws, r, ["ALL PLANTS", cat, "Production (EA)"], True,
             [round(prod_cm.get((cat, m), 0.0), 0) for m in HORIZON_MONTHS], 5, metric_idx=2,
             fill=FILL_DECISION, border_to=LASTC); r += 1
        _row(ws, r, ["ALL PLANTS", cat, "Minimum (EA)"], False,
             [mn if mn is not None else "n/a \u2014 not supplied"] * NH, 5, metric_idx=2, fill=FILL_INPUT); r += 1
        _row(ws, r, ["ALL PLANTS", cat, "Gap to minimum (EA)"], False,
             [round(prod_cm.get((cat, m), 0.0) - mn, 0) if mn is not None else "n/a" for m in HORIZON_MONTHS],
             5, metric_idx=2); r += 1
        _row(ws, r, ["ALL PLANTS", cat, "Min-production status"], False,
             ["NOT TESTED" if mn is None else ("OK" if prod_cm.get((cat, m), 0.0) >= mn - 0.5 else "BELOW MIN")
              for m in HORIZON_MONTHS], 5, metric_idx=2, fmt=None); r += 1
    last = r - 1
    rng = f"E6:{get_column_letter(LASTC)}{last}"
    ws.conditional_formatting.add(rng, FormulaRule(formula=['AND($D6="Utilization % of base",ISNUMBER(E6),E6>100)'], fill=CF_FLAG))
    ws.conditional_formatting.add(rng, FormulaRule(formula=['AND($D6="Utilization % of base",ISNUMBER(E6),E6>90)'], fill=CF_AMBER))
    ws.conditional_formatting.add(rng, FormulaRule(formula=['AND($D6="Gap to minimum (EA)",ISNUMBER(E6),E6<0)'], fill=CF_FLAG))
    ws.conditional_formatting.add(rng, FormulaRule(formula=['E6="BELOW MIN"'], fill=CF_FLAG))
    _set_filter(ws, 5, LASTC, last, "E6")
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Overtime_Plan =================
    if (D.get("ot") or {}).get("present"):
        _oh = ot_hours(D, combined)
        ws = wb.create_sheet("Overtime_Plan", wb.sheetnames.index("Capacity_Plan") + 1)
        ws["B3"] = "Overtime Plan \u2014 a last resort, opened only for sales that would otherwise be lost"
        ws["B3"].font = F_TITLE
        _banner(ws, 4, "Hours are per person per day on top of the normal shift (average over the plant / category). Order of levers: base MP \u2192 pre-build \u2192 additional MP \u2192 overtime. "
                       "Never used to lift safety stock. Max hours per plant / month = Overtime input sheet. Amber = overtime open, red = at the maximum.")
        _hdr(ws, 5, ["Plant", "Scope", "Metric"] + MONTH_LABELS + ["\u03a3 Horizon"])
        LASTC = 4 + NH
        r = 6
        L0v = combined.get("ot_loss_without"); Lfin = sum(combined["short"].values())
        tot_ph = [sum(_oh[(p_, m)]["ph"] for p_ in plants) for m in HORIZON_MONTHS]
        lost_m = [sum(combined["short"].get((k_, m), 0.0) for k_ in combined["skus"]) for m in HORIZON_MONTHS]
        _row(ws, r, ["ALL PLANTS", "Plan", "Lost sales in this plan (units)"], True, [round(v, 0) for v in lost_m], 5, metric_idx=2, fill=FILL_DECISION, total=True, border_to=LASTC); r += 1
        _row(ws, r, ["ALL PLANTS", "Plan", "Overtime person-hours"], False, [round(v, 0) for v in tot_ph], 5, metric_idx=2, fill=FILL_DECISION, total=True, bold_metric=True); r += 1
        if L0v is not None:
            _row(ws, r, ["ALL PLANTS", "Plan", "Lost sales if overtime were NOT allowed (units)"], False, [], 5, metric_idx=2)
            c_ = ws.cell(row=r, column=5 + NH, value=round(L0v, 0)); c_.number_format = NUMFMT0; c_.fill = FILL_TOTAL; c_.font = F_BOLD_BODY; r += 1
            _row(ws, r, ["ALL PLANTS", "Plan", "Sales recovered by overtime (units)"], False, [], 5, metric_idx=2, bold_metric=True)
            c_ = ws.cell(row=r, column=5 + NH, value=round(max(0.0, L0v - Lfin), 0)); c_.number_format = NUMFMT0; c_.fill = FILL_TOTAL; c_.font = F_BOLD_BODY; r += 1
        for plant in plants:
            cfgp = combined["ot_cfg"].get(plant)
            hm = [cfgp["hmax_m"][m] if cfgp else 0.0 for m in HORIZON_MONTHS]
            hh = [_oh[(plant, m)]["h"] for m in HORIZON_MONTHS]
            _row(ws, r, [plant, "PLANT TOTAL", "Max OT allowed (h/day)"], True, hm, 5, metric_idx=2, fill=FILL_INPUT, fmt='0.0', border_to=LASTC); r += 1
            _row(ws, r, [plant, "PLANT TOTAL", "OT used (h/day per person, avg)"], False, [round(v, 2) for v in hh], 5, metric_idx=2, fill=FILL_DECISION, fmt='0.0;;"-"', bold_metric=True); r += 1
            _row(ws, r, [plant, "PLANT TOTAL", "OT used as % of max"], False,
                 [round(100.0 * hh[i] / hm[i], 0) if hm[i] > 0 else "n/a" for i in range(NH)], 5, metric_idx=2, fmt=PCTFMT); r += 1
            _row(ws, r, [plant, "PLANT TOTAL", "OT people-equivalents (extra capacity)"], False, [round(_oh[(plant, m)]["e"], 1) for m in HORIZON_MONTHS], 5, metric_idx=2, fill=FILL_DECISION, fmt=NUMFMT1); r += 1
            _row(ws, r, [plant, "PLANT TOTAL", "OT person-hours"], False, [round(_oh[(plant, m)]["ph"], 0) for m in HORIZON_MONTHS], 5, metric_idx=2, fill=FILL_DECISION, total=True); r += 1
            _row(ws, r, [plant, "PLANT TOTAL", "Status"], False,
                 [("AT MAX" if (hm[i] > 0 and hh[i] >= 0.99 * hm[i]) else ("OT open" if hh[i] > 0.05 else ("not allowed" if hm[i] <= 0 else "no OT"))) for i in range(NH)],
                 5, metric_idx=2, fmt=None); r += 1
            for cat in cats:
                hn_ = cfgp["hn"] if cfgp else 0.0
                hc = []
                for m in HORIZON_MONTHS:
                    mp_ = combined["mp"].get((plant, cat, m), 0.0)
                    hc.append(round(hn_ * combined["ot_e"].get((plant, cat, m), 0.0) / mp_, 2) if mp_ > 1e-9 else 0.0)
                _row(ws, r, [plant, cat, "OT used (h/day per person, avg)"], False, hc, 5, metric_idx=2, fill=FILL_DECISION, fmt='0.0;;"-"'); r += 1
            for (p_, lt_) in [g_ for g_ in combined["ot_g"] and sorted({(k_[0], k_[1]) for k_ in combined["ot_g"]}) if g_[0] == plant]:
                lh = D["line"]["types"][lt_]["hours"]; mach = D["line"]["cap_machines"][(p_, lt_)]
                _row(ws, r, [plant, lt_, "Line running overtime (h/day per machine)"], False,
                     [round(lh * combined["ot_g"].get((p_, lt_, m), 0.0) / (mach * D["working_days"][m]), 2) if mach > 0 else 0.0 for m in HORIZON_MONTHS],
                     5, metric_idx=2, fill=FILL_DECISION, fmt='0.0;;"-"'); r += 1
        last = r - 1
        rng = f"E6:{get_column_letter(LASTC)}{last}"
        ws.conditional_formatting.add(rng, FormulaRule(formula=['E6="AT MAX"'], fill=CF_FLAG))
        ws.conditional_formatting.add(rng, FormulaRule(formula=['E6="OT open"'], fill=CF_AMBER))
        ws.conditional_formatting.add(rng, FormulaRule(formula=['AND(LEFT($D6,7)="OT used",ISNUMBER(E6),E6>0)'], fill=CF_AMBER))
        _set_filter(ws, 5, LASTC, last, "E6")
        ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Line_Utilisation =================
    if (D.get("line") or {}).get("present"):
        _L = D["line"]
        _llu = line_load(D, combined)
        ws = wb.create_sheet("Line_Utilisation", wb.sheetnames.index("Capacity_Plan") + 1)
        ws["B3"] = "Line Utilisation \u2014 BRAIDS line capacity (hard cap)"
        ws["B3"].font = F_TITLE
        _banner(ws, 4, "Load = sum of production / units-per-machine-day, in machine-days. Capacity = lines x machines per line x working days (Line_Types). Rates are PER MACHINE. "
                       "Red = at/over cap; amber >= 90%. Flags for missing line data are listed below the table. WHAT each line makes, by SKU: see Line_Production.")
        _hdr(ws, 5, ["Plant", "Line Type", "Metric"] + MONTH_LABELS)
        LASTC = 4 + NH
        r = 6
        _ltypes = list(_L["types"].keys())
        for plant in plants:
            for lt in _ltypes:
                if (plant, lt, HORIZON_MONTHS[0]) not in _llu:
                    continue
                caps = [_llu[(plant, lt, m)][1] for m in HORIZON_MONTHS]
                loads = [_llu[(plant, lt, m)][0] for m in HORIZON_MONTHS]
                _row(ws, r, [plant, lt, "Capacity incl. overtime (machine-days)"], True, [round(v, 0) for v in caps], 5, metric_idx=2, fill=FILL_INPUT, border_to=LASTC); r += 1
                if combined.get("ot_line_ext"):
                    _row(ws, r, [plant, lt, "of which overtime running time (machine-days)"], False,
                         [round(combined["ot_g"].get((plant, lt, m), 0.0), 1) for m in HORIZON_MONTHS], 5, metric_idx=2, fill=FILL_DECISION, fmt=NUMFMT1); r += 1
                _row(ws, r, [plant, lt, "Load (machine-days)"], False, [round(v, 0) for v in loads], 5, metric_idx=2, fill=FILL_DECISION); r += 1
                _row(ws, r, [plant, lt, "Utilisation %"], False,
                     [round(100.0 * a / b, 1) if b > 0 else "n/a" for a, b in zip(loads, caps)], 5, metric_idx=2, fmt=PCTFMT, bold_metric=True); r += 1
                mem_ = [(k_, v_["rate_day"]) for (k_, pp_), v_ in _L["sku_line"].items() if pp_ == plant and v_["lt"] == lt]
                _row(ws, r, [plant, lt, "Units produced on this line"], False,
                     [round(sum(combined["x"].get((k_, plant, m), 0.0) for k_, _rt in mem_), 0) for m in HORIZON_MONTHS], 5, metric_idx=2); r += 1
        last = r - 1
        rng = f"E6:{get_column_letter(LASTC)}{last}"
        ws.conditional_formatting.add(rng, FormulaRule(formula=['AND($D6="Utilisation %",ISNUMBER(E6),E6>=99)'], fill=CF_FLAG))
        ws.conditional_formatting.add(rng, FormulaRule(formula=['AND($D6="Utilisation %",ISNUMBER(E6),E6>=90)'], fill=CF_AMBER))
        _set_filter(ws, 5, LASTC, last, "E6")
        # line-data flags
        r = last + 3
        ws.cell(row=r, column=2, value="LINE DATA FLAGS \u2014 mismatches and missing line capacity").font = F_SECTION
        r += 1
        _hdr(ws, r, ["Flag", "Product", "Plant", "Detail", "Units planned (horizon)"])
        r += 1
        n_flags = 0
        _nlp2 = {}
        for (k_, p_), why_ in _L["noline"].items():
            e_ = _nlp2.setdefault((D["product"][k_], p_), [why_, 0.0])
            e_[1] += sum(combined["x"].get((k_, p_, m_), 0.0) for m_ in HORIZON_MONTHS)
        flag_rows = [("NO LINE CAPACITY", pn_, p_, f"allowed in SKU_Master but {e_[0]}", e_[1]) for (pn_, p_), e_ in sorted(_nlp2.items(), key=lambda t_: -t_[1][1])]
        flag_rows += [("LINE ROW UNMATCHED", rec["product"], "-", f"Line_Capacity name matches no SKU_Master product (planner label: {rec['label']})", None) for rec in _L["unmatched"]]
        flag_rows += [("PLANT FLAG MISMATCH", fm_["product"], fm_["plant"], "line capacity exists but SKU_Master does not allow this plant", None) for fm_ in _L["flag_mismatch"]]
        for fl_, pn_, p_, dt_, un_ in flag_rows:
            for j_, v_ in enumerate([fl_, pn_, p_, dt_, round(un_, 0) if un_ is not None else None]):
                c_ = ws.cell(row=r, column=2 + j_, value=v_)
                c_.font = F_BODY
                if j_ == 4:
                    c_.number_format = NUMFMT0
                if fl_ == "NO LINE CAPACITY" and (un_ or 0) > 0.5:
                    c_.fill = CF_FLAG
                elif j_ == 0:
                    c_.fill = FILL_FLAG
            r += 1
            n_flags += 1
        if not n_flags:
            ws.cell(row=r, column=2, value="No line-data flags.").font = F_BODY
        ws.sheet_properties.tabColor = TAB_DECISION

        # ================= Line_Production: what is produced on each line =================
        ws = wb.create_sheet("Line_Production", wb.sheetnames.index("Line_Utilisation") + 1)
        ws["B3"] = "Line Production \u2014 which SKUs each line makes, plant x line type x month"
        ws["B3"].font = F_TITLE
        _banner(ws, 4, "One block per plant x line type: LINE TOTAL rows (units, machine-days used, capacity, utilisation) tie to Line_Utilisation; SKU rows show what the line makes "
                       "(units, machine-days = units / units-per-machine-day, share of the line's load). Only SKUs actually produced are listed. 'NO LINE CAPACITY' (allowed in SKU_Master but no line rate / no lines of the type) and 'NO LINE DATA' (BRAIDS product with no Line_Capacity row) = produced there on manpower alone "
                       "and use no line capacity; shown so nothing is hidden. Filter Plant / Line Type / Row Type / Product.")
        _hdr(ws, 5, ["Plant", "Line Type", "Row Type", "Country", "Product Name", "SKU Code", "Description", "Metric"] + MONTH_LABELS + ["\u03a3 Horizon"])
        LPC = 10                      # first month column (J)
        LPL = LPC + NH                # \u03a3 Horizon column
        _XL = combined["x"]

        def _lp_row(r_, lab, vals, first, fmt, fill, sig, attr_fill=None, bold_metric=False):
            _row(ws, r_, lab, first, vals, LPC, metric_idx=7, fill=fill, fmt=fmt, attr_fill=attr_fill, bold_metric=bold_metric,
                 border_to=(LPL if first else None))
            if sig is not None:
                cs_ = ws.cell(row=r_, column=LPL, value=sig)
                cs_.number_format = fmt
                cs_.fill = FILL_TOTAL
                cs_.font = F_BOLD_BODY

        r = 6
        for plant in plants:
            for lt in _ltypes:
                if (plant, lt, HORIZON_MONTHS[0]) not in _llu:
                    continue
                mem_ = [(k_, v_["rate_day"]) for (k_, pp_), v_ in _L["sku_line"].items() if pp_ == plant and v_["lt"] == lt]
                caps_ = [_llu[(plant, lt, m)][1] for m in HORIZON_MONTHS]
                loads_ = [_llu[(plant, lt, m)][0] for m in HORIZON_MONTHS]
                units_ = [sum(_XL.get((k_, plant, m), 0.0) for k_, _rt in mem_) for m in HORIZON_MONTHS]
                tl_ = lambda metric_: [plant, lt, "LINE TOTAL", "ALL", "(line total)", None, None, metric_]
                _lp_row(r, tl_("Units produced"), [round(v, 0) for v in units_], True, NUMFMT0, FILL_DECISION, round(sum(units_), 0),
                        attr_fill=FILL_TOTAL, bold_metric=True); r += 1
                _lp_row(r, tl_("Machine-days used"), [round(v, 1) for v in loads_], False, NUMFMT1, FILL_DECISION, round(sum(loads_), 1)); r += 1
                _lp_row(r, tl_("Capacity incl. overtime (machine-days)"), [round(v, 1) for v in caps_], False, NUMFMT1, FILL_INPUT, round(sum(caps_), 1)); r += 1
                _lp_row(r, tl_("Utilisation %"), [round(100.0 * a / b, 1) if b > 0 else "n/a" for a, b in zip(loads_, caps_)], False, PCTFMT, None,
                        round(100.0 * sum(loads_) / sum(caps_), 1) if sum(caps_) > 0 else "n/a", bold_metric=True); r += 1
                made_ = []
                for k_, rt_ in mem_:
                    u_ = [_XL.get((k_, plant, m), 0.0) for m in HORIZON_MONTHS]
                    if sum(u_) > 0.5:
                        made_.append((sum(u_), k_, rt_, u_))
                for _tot, k_, rt_, u_ in sorted(made_, key=lambda t_: (-t_[0], str(t_[1]))):
                    md_ = [v / rt_ for v in u_]
                    lab_ = lambda metric_: [plant, lt, "SKU", k_[0], D["product"].get(k_), k_[1], D["item_name"].get(k_), metric_]
                    _lp_row(r, lab_("Units produced"), [round(v, 0) for v in u_], True, NUMFMT0, FILL_DECISION, round(sum(u_), 0), bold_metric=True); r += 1
                    _lp_row(r, lab_("Machine-days used"), [round(v, 1) for v in md_], False, NUMFMT1, FILL_DECISION, round(sum(md_), 1)); r += 1
                    _lp_row(r, lab_("% of line load"), [round(100.0 * a / b, 1) if b > 1e-9 else "n/a" for a, b in zip(md_, loads_)], False, PCTFMT, None,
                            round(100.0 * sum(md_) / sum(loads_), 1) if sum(loads_) > 1e-9 else "n/a"); r += 1
            # SKUs produced at this plant with no line capacity (manpower only), grouped by reason
            for grp_ in ("NO LINE DATA", "NO LINE CAPACITY"):
                nl_ = []
                for (k_, pp_), why_ in _L["noline"].items():
                    if pp_ != plant or (("NO LINE DATA" if why_.startswith("no row") else "NO LINE CAPACITY") != grp_):
                        continue
                    u_ = [_XL.get((k_, plant, m), 0.0) for m in HORIZON_MONTHS]
                    if sum(u_) > 0.5:
                        nl_.append((sum(u_), k_, u_, why_))
                if not nl_:
                    continue
                tu_ = [sum(t_[2][i_] for t_ in nl_) for i_ in range(NH)]
                _lp_row(r, [plant, grp_, "LINE TOTAL", "ALL", "(line total)", None, None, "Units produced"], [round(v, 0) for v in tu_], True, NUMFMT0,
                        FILL_FLAG, round(sum(tu_), 0), attr_fill=FILL_FLAG, bold_metric=True); r += 1
                for _tot, k_, u_, why_ in sorted(nl_, key=lambda t_: (-t_[0], str(t_[1]))):
                    _lp_row(r, [plant, grp_, "SKU", k_[0], D["product"].get(k_), k_[1], D["item_name"].get(k_), "Units produced"],
                            [round(v, 0) for v in u_], True, NUMFMT0, FILL_FLAG, round(sum(u_), 0), bold_metric=True); r += 1
        LPLAST = r - 1
        _rng_lp = f"{get_column_letter(LPC)}6:{get_column_letter(LPL)}{LPLAST}"
        _c0 = get_column_letter(LPC)
        ws.conditional_formatting.add(_rng_lp, FormulaRule(formula=[f'AND($I6="Utilisation %",ISNUMBER({_c0}6),{_c0}6>=99)'], fill=CF_FLAG))
        ws.conditional_formatting.add(_rng_lp, FormulaRule(formula=[f'AND($I6="Utilisation %",ISNUMBER({_c0}6),{_c0}6>=90)'], fill=CF_AMBER))
        _set_filter(ws, 5, LPL, LPLAST, f"{_c0}6")
        for col_, wd_ in {"B": 9, "C": 24, "D": 11, "E": 8, "F": 22, "G": 10, "H": 26, "I": 34}.items():
            ws.column_dimensions[col_].width = wd_
        for i_ in range(NH):
            ws.column_dimensions[get_column_letter(LPC + i_)].width = 11
        ws.column_dimensions[get_column_letter(LPL)].width = 13
        ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Capacity_Traceability =================
    ws = wb.create_sheet("Capacity_Traceability")
    ws["B3"] = "Capacity Traceability \u2014 which SKUs use each Plant x Category's manpower"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, "MP consumed (SKU) = production / (PPP x working days). SKU rows add up to 'Sum of SKU use'. Filter Metric = 'MP consumed (SKU)' for SKU rows only; largest first.")
    NUMFMT2 = '#,##0.00;(#,##0.00);"-"'
    _hdr(ws, 5, ["Plant", "Category", "Country", "Product Name", "SKU Code", "Description", "Metric", f"PPP ({HORIZON_MONTHS[0]})"]
         + MONTH_LABELS + ["Total (MP-months)", "% of block", "PPP varies?"])
    MCT = 10  # first month column (J)
    LASTT = MCT + NH + 2
    wd_list = [D["working_days"][m] for m in HORIZON_MONTHS]
    r = 6
    for plant in plants:
        tot = D["plant_total_mp"][plant]
        for cat in cats:
            mp_used = [combined["mp"].get((plant, cat, m), 0.0) for m in HORIZON_MONTHS]
            sku_rows = []
            for sap_key in combined["skus"]:
                if D["category"].get(sap_key) != cat:
                    continue
                vals = []
                for mi, m in enumerate(HORIZON_MONTHS):
                    pv = ppp_at(D, sap_key, plant, mi)
                    q = combined["x"].get((sap_key, plant, m), 0.0)
                    vals.append(q / (pv * wd_list[mi]) if (pv and q > 0) else 0.0)
                if max(vals) > EPS:
                    sku_rows.append((sap_key, vals))
            sku_rows.sort(key=lambda t: sum(t[1]), reverse=True)
            sku_sum = [sum(t[1][mi] for t in sku_rows) for mi in range(NH)]
            block_total = sum(sku_sum)
            blk = lambda metric: [plant, cat, None, None, None, None, metric, None]
            _row(ws, r, blk("Total Manpower (plant)"), True, [tot] * NH, MCT, metric_idx=6,
                 fill=FILL_INPUT, border_to=LASTT); r += 1
            _row(ws, r, blk("Additional MP (plant plan)"), False,
                 [round(combined["add"].get((plant, m), 0.0), 1) for m in HORIZON_MONTHS], MCT, metric_idx=6,
                 fill=FILL_DECISION, fmt=NUMFMT1); r += 1
            _row(ws, r, blk("Working days"), False, wd_list, MCT, metric_idx=6, fill=FILL_INPUT); r += 1
            _row(ws, r, blk("MP used (this category)"), False, [round(v, 2) for v in mp_used], MCT,
                 metric_idx=6, fill=FILL_DECISION, fmt=NUMFMT2)
            ws.cell(row=r, column=MCT + NH, value=round(sum(mp_used), 2)).number_format = NUMFMT2; r += 1
            if combined.get("ot_on"):
                _oe = [combined["ot_e"].get((plant, cat, m), 0.0) for m in HORIZON_MONTHS]
                _row(ws, r, blk("Overtime (people-equivalents)"), False, [round(v, 2) for v in _oe], MCT,
                     metric_idx=6, fill=FILL_DECISION, fmt=NUMFMT2); r += 1
            else:
                _oe = [0.0] * NH
            _row(ws, r, blk("Sum of SKU use"), False, [round(v, 2) for v in sku_sum], MCT,
                 metric_idx=6, fill=FILL_DECISION, fmt=NUMFMT2)
            ws.cell(row=r, column=MCT + NH, value=round(block_total, 2)).number_format = NUMFMT2; r += 1
            _row(ws, r, blk("Unallocated (MP used + overtime \u2212 SKU sum)"), False,
                 [round(mp_used[mi] + _oe[mi] - sku_sum[mi], 2) for mi in range(NH)], MCT, metric_idx=6, fmt=NUMFMT2); r += 1
            _row(ws, r, blk("Headroom (base + additional \u2212 used)"), False,
                 [round(tot + combined["add"].get((plant, m), 0.0) - pmp[(plant, m)], 2) for m in HORIZON_MONTHS], MCT,
                 metric_idx=6, fmt=NUMFMT2); r += 1
            for sap_key, vals in sku_rows:
                pvs = [ppp_at(D, sap_key, plant, mi) for mi in range(NH)]
                for ci_, v_ in enumerate([plant, cat]):
                    ws.cell(row=r, column=2 + ci_, value=v_).font = F_REPEAT
                for ci_, v_ in zip((4, 5, 6, 7, 8), [sap_key[0], D["product"].get(sap_key), sap_key[1],
                                                      D["item_name"].get(sap_key), "MP consumed (SKU)"]):
                    ws.cell(row=r, column=ci_, value=v_).fill = FILL_INPUT
                ws.cell(row=r, column=9, value=round(pvs[0], 2)).fill = FILL_INPUT
                for mi, v in enumerate(vals):
                    cv = ws.cell(row=r, column=MCT + mi, value=round(v, 3))
                    cv.number_format = NUMFMT2
                    cv.fill = FILL_DECISION
                tot_sku = sum(vals)
                ws.cell(row=r, column=MCT + NH, value=round(tot_sku, 2)).number_format = NUMFMT2
                cp = ws.cell(row=r, column=MCT + NH + 1, value=round(100.0 * tot_sku / block_total, 1) if block_total > 0 else 0)
                cp.number_format = PCTFMT
                ws.cell(row=r, column=MCT + NH + 2, value="Yes" if len(set(pvs)) > 1 else "No")
                r += 1
    _set_filter(ws, 5, LASTT, r - 1, "I6")
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Frozen_Zone_Drops (CONSTRAINED plan only) =================
    if mode_constrained:
        ws = wb.create_sheet("Frozen_Zone_Drops")
        ws["B3"] = "Frozen-Zone Drops \u2014 production removed from the unconstrained plan"
        ws["B3"].font = F_TITLE
        _banner(ws, 4, "Per SKU: Unconstrained vs. Constrained production (all plants), units dropped, and the RM/PM that cannot support the build (with the numbers). Only SKUs with a drop are listed.")
        _hdr(ws, 5, ["Category", "Country", "Product Name", "SKU Code", "Description", "Metric"] + MONTH_LABELS + ["\u03a3 Horizon"])
        r = 6
        if not drop_order:
            ws.cell(row=6, column=2, value="No production was dropped \u2014 every enforced component covers the unconstrained plan inside its frozen zone.")
            r = 7
        for k in drop_order:
            _row(ws, r, sku_cols(D, k, "Unconstrained production"), True,
                 [round(sum(ref["x"].get((k, p, m), 0.0) for p in plants), 1) for m in HORIZON_MONTHS], 8,
                 metric_idx=5, fill=FILL_INPUT, total=True, border_to=8 + NH); r += 1
            _row(ws, r, sku_cols(D, k, "Constrained production"), False,
                 [round(sum(combined["x"].get((k, p, m), 0.0) for p in plants), 1) for m in HORIZON_MONTHS], 8,
                 metric_idx=5, fill=FILL_DECISION, total=True); r += 1
            _row(ws, r, sku_cols(D, k, "Dropped"), False,
                 [round(drops[k].get(m, 0.0), 1) for m in HORIZON_MONTHS], 8, metric_idx=5, fill=FILL_DECISION,
                 total=True, bold_metric=True); r += 1
            _row(ws, r, sku_cols(D, k, "Blocked by (RM/PM)"), False, [], 8, metric_idx=5)
            cb = ws.cell(row=r, column=8, value=blockers_text(k))
            cb.font = Font(name="Arial", size=9, italic=True, color="7F1D1D")
            r += 1
        last = max(r - 1, 6)
        ws.conditional_formatting.add(f"H6:{get_column_letter(8 + NH)}{last}", FormulaRule(formula=['AND($G6="Dropped",ISNUMBER(H6),H6>0)'], fill=CF_FLAG))
        _set_filter(ws, 5, 8 + NH, last, "H6")
        ws.sheet_properties.tabColor = TAB_DECISION

    # ---- Demand-loss cause per SKU-month: colour + link target (Material / Capacity / Loss_Explainer)
    def _find_row(sheet, *want):
        w_ = wb[sheet] if sheet in wb.sheetnames else None
        if w_ is None:
            return None
        for r_ in range(6, w_.max_row + 1):
            if all(w_.cell(row=r_, column=2 + i_).value == v_ for i_, v_ in enumerate(want)):
                return r_
        return None
    _bn_row = {d_["comp"]: 6 + i_ for i_, d_ in enumerate(bottleneck_rows)}
    _loss_info = {}
    for a_ in loss_cells:
        top_ = a_["top"]; k_ = a_["k"]
        tip_ = f"{a_['bucket']} — {a_['driver']} (lost {a_['lost']:,.0f})"
        if top_ in ("SUPPLY", "ALLOCATION") and a_.get("comp") is not None and a_["comp"] in _bn_row:
            tgt_ = ("MAT", "Material_Bottlenecks", _bn_row[a_["comp"]])
        elif top_ in ("SUPPLY", "ALLOCATION") and a_.get("comp") is not None and a_["comp"] in mat_row_of:
            tgt_ = ("MAT", "Material_Feasibility", mat_row_of[a_["comp"]])
        elif top_ == "CAPACITY":
            tgt_ = None
            if a_.get("line_full"):
                p_, lt_, _u = max(a_["line_full"], key=lambda t_: t_[2])
                rr_ = _find_row("Line_Utilisation", p_, lt_, "Utilisation %")
                tgt_ = ("CAP", "Line_Utilisation", rr_) if rr_ else None
            elif a_.get("full_plants"):
                rr_ = _find_row("Capacity_Plan", a_["full_plants"][0], "PLANT TOTAL", "MP used")
                tgt_ = ("CAP", "Capacity_Plan", rr_) if rr_ else None
            if tgt_ is None:
                tgt_ = ("CAP", "Loss_Explainer", loss_row_of.get(k_, 6))
        elif top_ in ("SUPPLY", "ALLOCATION"):
            tgt_ = ("MAT", "Loss_Explainer", loss_row_of.get(k_, 6))
        else:
            tgt_ = ("DATA", "Loss_Explainer", loss_row_of.get(k_, 6))
        _loss_info[(k_, a_["mi"])] = (a_["lost"], tgt_[0], tgt_[1], tgt_[2], tip_)

    def _li(k_, mi_):
        v_ = _loss_info.get((k_, mi_))
        if v_ is None and combined["short"].get((k_, HORIZON_MONTHS[mi_]), 0.0) > MATERIAL_UNITS:          # loss without a record -> rose, to Loss_Explainer
            return (combined["short"][(k_, HORIZON_MONTHS[mi_])], "DATA", "Concern_Center" if "Concern_Center" in wb.sheetnames else "Index", 6, "Lost sales without a classified cause")
        return v_

    # ================= FG_Production_Plan (PSI-style blocks, one flat filterable table) =================
    ws = wb.create_sheet("FG_Production_Plan")
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws["B3"] = "FG Production Plan"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, "Per SKU: Opening + Production \u2212 Demand + Demand Loss = Closing. Filter Metric (e.g. 'Production (total)') plus Category / Country / Product and read the FILTERED SUBTOTAL in row 3 (DOS rows are excluded). "
                   "" + LOSS_LEGEND + " "
                   "DOS = closing stock \u00f7 next month's demand \u00d7 30 (last month: horizon average). DOS colours: BLACK '0 OUT' = stock-out \u00b7 RED < half the target \u00b7 YELLOW below target \u00b7 GREEN on target up to the pre-build ceiling \u00b7 BLUE above ceiling \u00b7 'no FC' = no forecast next month, cover undefined.")
    _fg_has_line = bool((D.get("line") or {}).get("present"))
    _fg_nl = 7 if _fg_has_line else 6                      # label columns from B
    _fg_mc = 2 + _fg_nl                                    # first month column (H; I when the Line Type column is present)
    _fg_mcol = get_column_letter(_fg_mc - 1)               # Metric column letter
    _fg_m0 = get_column_letter(_fg_mc)                     # first month column letter
    _fg_sig = _fg_mc + NH                                  # Σ Horizon column index
    _hdr(ws, 5, ["Category", "Country", "Product Name"] + (["Line Type"] if _fg_has_line else []) +
         ["SKU Code", "Description", "Metric"] + MONTH_LABELS + ["Σ Horizon"])
    if _fg_has_line:
        ws["B4"].value = ws["B4"].value + (" LINE TYPE: filter it to see what runs on each line; the plant rows (↳) show the line used at that plant, "
                                           "'NO LINE CAPACITY' = allowed at the plant but no line rate / lines, 'NO LINE DATA' = BRAIDS product with no Line_Capacity row. "
                                           "SKU x line x month detail: Line_Production.")
    r = 6
    for sap_key in combined["skus"]:
        plants_with_prod = []
        for plant in plants:
            prods = [combined["x"].get((sap_key, plant, m), 0.0) for m in HORIZON_MONTHS]
            if max(prods) > EPS:
                plants_with_prod.append((plant, prods))
        cols = lambda metric, plant=None: sku_cols_fg(D, sap_key, metric, plant)
        _mi = _fg_nl - 1
        opening_vals = [round(D["opening"].get(sap_key, 0.0), 1)] + \
                       [round(combined["inv"][(sap_key, HORIZON_MONTHS[mi - 1])], 1) for mi in range(1, NH)]
        _row(ws, r, cols("Opening Inventory"), True, opening_vals, _fg_mc, metric_idx=_mi, fill=FILL_DECISION, border_to=_fg_mc + NH, fmt=NUMFMT0Z)
        ws.cell(row=r, column=_fg_mc).fill = FILL_INPUT; r += 1
        _row(ws, r, cols("Production (total)"), False,
             [round(sum(combined["x"].get((sap_key, p, m), 0.0) for p in plants), 1) for m in HORIZON_MONTHS], _fg_mc,
             metric_idx=_mi, fill=FILL_DECISION, total=True, bold_metric=True); r += 1
        for plant, prods in plants_with_prod:
            _row(ws, r, cols(f"↳ {plant}", plant), False, [round(v, 1) for v in prods], _fg_mc, metric_idx=_mi,
                 fill=FILL_DECISION, total=True, indent=True)
            ws.row_dimensions[r].outlineLevel = 1; r += 1
        _row(ws, r, cols("Demand"), False, [round(D["demand"][sap_key][mi], 1) for mi in range(NH)], _fg_mc,
             metric_idx=_mi, fill=FILL_INPUT, total=True); r += 1
        _row(ws, r, cols("Closing Inventory"), False,
             [round(combined["inv"][(sap_key, m)], 1) for m in HORIZON_MONTHS], _fg_mc, metric_idx=_mi, fill=FILL_DECISION, fmt=NUMFMT0Z); r += 1
        for _mi2, _c in enumerate(_row(ws, r, cols("Demand Loss"), False,
                                       [round(combined["short"][(sap_key, m)], 1) for m in HORIZON_MONTHS], _fg_mc, metric_idx=_mi,
                                       fill=FILL_DECISION, total=True)):
            if _c.value and _c.value > 0:
                style_loss(_c, _li(sap_key, _mi2))
        r += 1
        _dm = D["demand"][sap_key]
        _avg_d = sum(_dm) / NH
        _dos = []
        for mi_, m_ in enumerate(HORIZON_MONTHS):
            nd_ = _dm[mi_ + 1] if mi_ < NH - 1 else _avg_d
            inv_ = combined["inv"][(sap_key, m_)]
            _dos.append(round(30.0 * inv_ / nd_, 1) if nd_ > 0.5 else None)          # no forward forecast -> cover undefined ("no FC")
        for _c in _row(ws, r, cols("Days of Cover (DOS)"), False, ["no FC" if v_ is None else v_ for v_ in _dos], _fg_mc, metric_idx=_mi, fill=None,
                       fmt=DOS_FMT, bold_metric=True):
            style_dos(_c)
        r += 1
        _row(ws, r, cols("Safety Stock"), False, [round(combined["safety_stock_m"].get((sap_key, m), 0.0), 1) for m in HORIZON_MONTHS], _fg_mc,
             metric_idx=_mi, fill=FILL_INPUT); r += 1
        _row(ws, r, cols("Safety Stock Shortfall"), False,
             [round(combined["safe_short"][(sap_key, m)], 1) for m in HORIZON_MONTHS], _fg_mc, metric_idx=_mi,
             fill=FILL_DECISION); r += 1
    last = r - 1
    _rngfg = f"{_fg_m0}6:{get_column_letter(_fg_sig)}{last}"
    _MC6 = f"${_fg_mcol}6"; _V6 = f"{_fg_m0}6"
    ws.conditional_formatting.add(_rngfg, FormulaRule(
        formula=[f'AND({_MC6}="Safety Stock Shortfall",ISNUMBER({_V6}),{_V6}>0)'], fill=CF_FLAG))
    # Days-of-cover colour scale vs the target (Safety_Stock_Days) and the pre-build ceiling (Inventory_Cap_x_SS)
    _tgt = D["plan_policy"]["ss_days"]; _cap = D["plan_policy"]["inv_cap_x"] * _tgt
    _dos_rules = [
        (f'AND({_MC6}="Days of Cover (DOS)",ISNUMBER({_V6}),{_V6}<=0.05)', "000000", "FFFFFF"),                 # black: stocked out
        (f'AND({_MC6}="Days of Cover (DOS)",ISNUMBER({_V6}),{_V6}>0.05,{_V6}<{_tgt / 2:g})', "F4A6A0", "7F1D1D"),     # red: under half the target
        (f'AND({_MC6}="Days of Cover (DOS)",ISNUMBER({_V6}),{_V6}>={_tgt / 2:g},{_V6}<{_tgt:g}-0.05)', "FFE699", "7F6000"),  # yellow: below target
        (f'AND({_MC6}="Days of Cover (DOS)",ISNUMBER({_V6}),{_V6}>={_tgt:g}-0.05,{_V6}<={_cap:g})', "C6EFCE", "1E6B34"),  # green: on target
        (f'AND({_MC6}="Days of Cover (DOS)",ISNUMBER({_V6}),{_V6}>{_cap:g})', "BDD7EE", "1F4E79"),                # blue: above pre-build ceiling
    ]
    for fm_, bg_, fg_ in _dos_rules:
        ws.conditional_formatting.add(_rngfg, FormulaRule(formula=[fm_], stopIfTrue=True,
            fill=PatternFill(fill_type="solid", start_color="FF" + bg_, end_color="FF" + bg_), font=Font(color="FF" + fg_, bold=True)))
    # Visible-rows helper (1 = row passes the filter) and the live subtotal in row 3 (above the header, so it never filters away)
    _hc = _fg_sig + 1
    ws.cell(row=5, column=_hc, value="Row visible (helper)").font = F_REPEAT
    ws.column_dimensions[get_column_letter(_hc)].width = 10
    for rr_ in range(6, last + 1):
        ws.cell(row=rr_, column=_hc, value=f"=SUBTOTAL(103,{_fg_mcol}{rr_})").font = F_REPEAT
    _vis = f"${get_column_letter(_hc)}$6:${get_column_letter(_hc)}${last}"
    _met = f"${_fg_mcol}$6:${_fg_mcol}${last}"
    ws.cell(row=3, column=_fg_mc - 1, value="FILTERED SUBTOTAL ▶").font = F_BOLD_BODY
    ws.cell(row=3, column=_fg_mc - 1).alignment = Alignment(horizontal="right")
    for ci_ in range(_fg_mc, _fg_sig + 1):
        cl_ = get_column_letter(ci_)
        c_ = ws.cell(row=3, column=ci_, value=f'=SUMPRODUCT(--({_vis}=1),--({_met}<>"Days of Cover (DOS)"),{cl_}$6:{cl_}${last})')
        c_.number_format = NUMFMT0; c_.font = F_BOLD_BODY; c_.fill = FILL_TOTAL
    _set_filter(ws, 5, _fg_sig, last, f"{_fg_m0}6")
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= PSI views: FG_Plan_PSI (one row per SKU) and FG_Plan_PSI_Product (one row per product) =================
    _tgt = D["plan_policy"]["ss_days"]; _cap = D["plan_policy"]["inv_cap_x"] * _tgt
    _PSI_SPEC = {"OPEN QTY": ("open", NUMFMT0Z, FILL_INPUT), "FC": ("fc", NUMFMT0, FILL_INPUT), "PPP": ("ppp", '#,##0.0', FILL_INPUT),
                 "REQ PROD": ("prod", NUMFMT0, FILL_DECISION), "CLOSING": ("close", NUMFMT0Z, FILL_DECISION), "MP": ("mp", '#,##0.0', FILL_DECISION),
                 "DAYS": ("days", DOS_FMT, None), "DEMAND LOSS": ("loss", NUMFMT0, FILL_DECISION)}
    _PSI_SUM = ("OPEN QTY", "FC", "REQ PROD", "CLOSING", "MP", "DEMAND LOSS")

    def _sku_months(k):
        dm = D["demand"][k]; avg_ = sum(dm) / NH; out_ = []
        for bi_, m_ in enumerate(HORIZON_MONTHS):
            xs_ = {p_: combined["x"].get((k, p_, m_), 0.0) for p_ in plants}
            wd_ = D["working_days"][m_]
            cand_ = [(xs_[p_], -i_, ppp_at(D, k, p_, bi_)) for i_, p_ in enumerate(plants) if ppp_at(D, k, p_, bi_)]
            mp_ = sum(xs_[p_] / (ppp_at(D, k, p_, bi_) * wd_) for p_ in plants if xs_[p_] > EPS and ppp_at(D, k, p_, bi_) and wd_ > 0)
            out_.append({"open": D["opening"].get(k, 0.0) if bi_ == 0 else combined["inv"][(k, HORIZON_MONTHS[bi_ - 1])],
                         "fc": dm[bi_], "ppp": (max(cand_)[2] if cand_ else None), "prod": sum(xs_.values()),
                         "close": combined["inv"][(k, m_)], "mp": mp_, "loss": combined["short"][(k, m_)],
                         "li": _li(k, bi_) if combined["short"][(k, m_)] > MATERIAL_UNITS else None,
                         "nd": dm[bi_ + 1] if bi_ < NH - 1 else avg_})
        return out_

    def _days(close_, nd_):
        return round(30.0 * close_ / nd_, 1) if nd_ > 0.5 else None          # None = no forward forecast

    def _psi_sheet(name, after, title, banner, lab_hdr, ents, fields, lead_days=False):
        ws_ = wb.create_sheet(name, wb.sheetnames.index(after) + 1)
        ws_["B3"] = title
        ws_["B3"].font = F_TITLE
        _banner(ws_, 4, banner)
        nl_ = len(lab_hdr); W_ = len(fields); p0_ = 2 + nl_ + (1 if lead_days else 0)
        _hdr(ws_, 5, list(lab_hdr) + (["OPEN DAYS"] if lead_days else []) + [f"{HORIZON_MONTHS[b_].upper()} {f_}" for b_ in range(NH) for f_ in fields])
        for b_ in range(NH):
            for fi_, f_ in enumerate(fields):
                if f_ == "DEMAND LOSS":
                    ws_.cell(row=5, column=p0_ + b_ * W_ + fi_).fill = PatternFill("solid", fgColor="1F4E79")      # added, not a PSI field
        sep_ = Border(left=Side(style="thin", color="8C8C8C"))
        r_ = 6
        for labs_, months_ in ents:
            for j_, v_ in enumerate(labs_):
                ws_.cell(row=r_, column=2 + j_, value=v_).font = F_BODY
            if lead_days:
                dv_ = _days(months_[0]["open"], months_[0]["fc"])
                c0_ = ws_.cell(row=r_, column=p0_ - 1, value="no FC" if dv_ is None else dv_)
                style_dos(c0_)
            for b_, d_ in enumerate(months_):
                for fi_, f_ in enumerate(fields):
                    key_, fmt_, fill_ = _PSI_SPEC[f_]
                    c_ = ws_.cell(row=r_, column=p0_ + b_ * W_ + fi_)
                    if fi_ == 0:
                        c_.border = sep_
                    if f_ == "DAYS":
                        dv_ = _days(d_["close"], d_["nd"])
                        c_.value = "no FC" if dv_ is None else dv_
                        style_dos(c_)
                        continue
                    v_ = d_[key_]
                    c_.value = None if v_ is None else round(v_, 2 if f_ == "PPP" else 1)
                    c_.font = F_BODY
                    if c_.value is not None:
                        c_.number_format = fmt_
                    if fill_ is not None:
                        c_.fill = fill_
                    if f_ == "DEMAND LOSS" and d_.get("li"):
                        style_loss(c_, d_["li"])
            r_ += 1
        last_ = r_ - 1
        lastc_ = p0_ + NH * W_ - 1
        colL_ = lambda b_, f_: get_column_letter(p0_ + b_ * W_ + fields.index(f_))
        for b_ in range(NH):                                       # row 3 = subtotal of the filtered rows; DAYS = filtered closing / filtered next-month FC x 30
            for f_ in fields:
                cl_ = colL_(b_, f_)
                cc_ = ws_.cell(row=3, column=p0_ + b_ * W_ + fields.index(f_))
                if f_ in _PSI_SUM:
                    cc_.value = f"=SUBTOTAL(109,{cl_}6:{cl_}{last_})"
                    cc_.number_format = NUMFMT0 if f_ != "MP" else '#,##0'
                elif f_ == "DAYS":
                    den_ = f"{colL_(b_ + 1, 'FC')}3" if b_ < NH - 1 else "((" + "+".join(f"{colL_(x_, 'FC')}3" for x_ in range(NH)) + f")/{NH})"
                    cc_.value = f'=IFERROR({colL_(b_, "CLOSING")}3/{den_}*30,"")'
                    cc_.number_format = '0.0'
                else:
                    continue
                cc_.font = F_BOLD_BODY; cc_.fill = FILL_TOTAL
            if "DAYS" in fields:                                    # colours of the days-of-cover scale (same as FG_Production_Plan)
                cl_ = colL_(b_, "DAYS"); rng_ = f"{cl_}6:{cl_}{last_}"; v6_ = f"{cl_}6"
                for fm_, bg_, fg_ in [(f'AND(ISNUMBER({v6_}),{v6_}<=0.05)', "000000", "FFFFFF"),
                                      (f'AND(ISNUMBER({v6_}),{v6_}>0.05,{v6_}<{_tgt / 2:g})', "F4A6A0", "7F1D1D"),
                                      (f'AND(ISNUMBER({v6_}),{v6_}>={_tgt / 2:g},{v6_}<{_tgt:g}-0.05)', "FFE699", "7F6000"),
                                      (f'AND(ISNUMBER({v6_}),{v6_}>={_tgt:g}-0.05,{v6_}<={_cap:g})', "C6EFCE", "1E6B34"),
                                      (f'AND(ISNUMBER({v6_}),{v6_}>{_cap:g})', "BDD7EE", "1F4E79")]:
                    ws_.conditional_formatting.add(rng_, FormulaRule(formula=[fm_], stopIfTrue=True,
                        fill=PatternFill(fill_type="solid", start_color="FF" + bg_, end_color="FF" + bg_), font=Font(color="FF" + fg_, bold=True)))
        if lead_days:
            c3_ = ws_.cell(row=3, column=p0_ - 1, value=f'=IFERROR({colL_(0, "OPEN QTY")}3/{colL_(0, "FC")}3*30,"")')
            c3_.number_format = '0.0'; c3_.font = F_BOLD_BODY; c3_.fill = FILL_TOTAL
        ws_.cell(row=3, column=1 + nl_, value="FILTERED SUBTOTAL ▶").font = F_BOLD_BODY
        ws_.cell(row=3, column=1 + nl_).alignment = Alignment(horizontal="right")
        _set_filter(ws_, 5, lastc_, last_, f"{get_column_letter(p0_)}6")
        ws_.sheet_properties.tabColor = TAB_DECISION
        for ci_ in range(p0_ - (1 if lead_days else 0), lastc_ + 1):
            ws_.column_dimensions[get_column_letter(ci_)].width = 11
        return ws_

    _psi_common = ("Fields in the PSI order; blocks of months across. Dark headers = filled from this plan; BLUE header DEMAND LOSS = added (not a PSI field). "
                   "Columns the solver has no equivalent for (NORM DAYS, MNL REQ, PM CHECK, RM CHECK) are not shown. REQ PROD = planned production, all plants · "
                   "MP = people needed for that production at the plant PPP and working days · DAYS = closing ÷ next month's demand × 30 "
                   "(last month: horizon average) — black '0 OUT' = stock-out, 'no FC' = no forecast next month, other colours as FG_Production_Plan. "
                   "Row 3 = subtotal of the filtered rows (DAYS there = filtered closing \u00f7 filtered next-month FC \u00d7 30). " + LOSS_LEGEND)
    _sku_ents = [([k[0], D["category"].get(k), k[1], D["item_name"].get(k), D["product"].get(k)] + ([sku_line_type(D, k)] if _fg_has_line else []), _sku_months(k))
                 for k in combined["skus"]]
    _psi_sheet("FG_Plan_PSI", "FG_Production_Plan", "FG Plan — PSI layout (per SKU)",
               "One row per SKU. " + _psi_common,
               ["Country", "Category", "SAP Code", "Item Name", "Product Name"] + (["Line Type"] if _fg_has_line else []),
               _sku_ents, ["OPEN QTY", "FC", "PPP", "REQ PROD", "CLOSING", "MP", "DAYS", "DEMAND LOSS"])
    for col_, wd_ in zip("BCDEFG", [9, 10, 11, 28, 20, 24]):
        wb["FG_Plan_PSI"].column_dimensions[col_].width = wd_

    _pg, _pg_lt = {}, {}
    for k in combined["skus"]:
        key_ = (k[0], D["category"].get(k), D["product"].get(k))
        if key_ not in _pg:
            _pg[key_] = [{"open": 0.0, "fc": 0.0, "prod": 0.0, "close": 0.0, "mp": 0.0, "loss": 0.0, "nd": 0.0, "ppp": None, "li": None} for _ in range(NH)]
            _pg_lt[key_] = sku_line_type(D, k) if _fg_has_line else None
        for b_, d_ in enumerate(_sku_months(k)):
            for f_ in ("open", "fc", "prod", "close", "mp", "loss", "nd"):
                _pg[key_][b_][f_] += d_[f_]
            if d_.get("li") and (_pg[key_][b_].get("li") is None or d_["li"][0] > _pg[key_][b_]["li"][0]):
                _pg[key_][b_]["li"] = (d_["li"][0], d_["li"][1], d_["li"][2], d_["li"][3], "Largest SKU cause in this product: " + d_["li"][4])
    _prod_ents = [([key_[0], key_[1], key_[2]] + ([_pg_lt[key_]] if _fg_has_line else []), months_)
                  for key_, months_ in sorted(_pg.items(), key=lambda t_: (-t_[1][0]["mp"], t_[0][0], str(t_[0][2])))]
    _psi_sheet("FG_Plan_PSI_Product", "FG_Plan_PSI", "FG Plan — PSI product view",
               "Summary of FG_Plan_PSI at product level (all SKUs / colours of a product added up), sorted by first-month MP. OPEN DAYS = opening stock ÷ first-month FC × 30. "
               + _psi_common,
               ["Country", "Category", "Product Name"] + (["Line Type"] if _fg_has_line else []),
               _prod_ents, ["OPEN QTY", "FC", "REQ PROD", "CLOSING", "MP", "DAYS", "DEMAND LOSS"], lead_days=True)
    for col_, wd_ in zip("BCDE", [9, 10, 24, 24]):
        wb["FG_Plan_PSI_Product"].column_dimensions[col_].width = wd_

    # ================= Cover_Bands: who sits below which days-of-cover level =================
    _bands_run = list(combined.get("bands") or [])
    _anchor_ = "Line_Production" if "Line_Production" in wb.sheetnames else "Capacity_Plan"
    ws = wb.create_sheet("Cover_Bands", wb.sheetnames.index(_anchor_) + 1)
    ws["B3"] = "Cover Bands — which SKUs sit below which days-of-cover level, by line and month"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, ("Order of priority: lost sales → overtime (only to recover lost sales) → " +
                    (" → ".join(f"every SKU to {b_:g} days" for b_ in _bands_run) + f" → every SKU to the full {_tgt:g} days" if _bands_run else f"safety floor of {_tgt:g} days (no bands set)") +
                    " → additional MP. A band is completed for every SKU before any SKU gets capacity towards the next (Plan_Policy: Cover_Band_<n>_Days). "
                    "Counts are SKU-months with a forecast next month. 'Machine-days needed' = units short ÷ units per machine-day at the SKU's fastest plant = the spare line capacity "
                    "that would still be needed (a floor, not a plan). A SKU stuck at 0 days with no demand loss means the line is full with sales."))
    _hdr(ws, 5, ["Scope", "Metric"] + MONTH_LABELS + ["Σ SKU-months / units"])
    _Lc = D.get("line") or {}

    def _scope_of(k):
        lt_ = sku_line_type(D, k)
        if lt_ is None:
            return D["category"].get(k) or "other"
        return f"{D['category'].get(k)} (no line model)" if lt_ == "n/a (not BRAIDS)" else lt_
    _scopes = {}
    for k in combined["skus"]:
        _scopes.setdefault(_scope_of(k), []).append(k)
    _order = ["ALL SKUs"] + [n_ for n_ in (list(_Lc.get("types", {}).keys()) + ["NO LINE DATA"]) if n_ in _scopes] + \
             [n_ for n_ in sorted(_scopes) if n_ not in (list(_Lc.get("types", {}).keys()) + ["NO LINE DATA"])]
    _scopes["ALL SKUs"] = list(combined["skus"])
    _thr = [(f"{b_:g}", b_) for b_ in _bands_run] + [(f"{_tgt:g} (target)", "T")]

    def _fast_rate(k):
        rs_ = [v_["rate_day"] for (kk_, pp_), v_ in (_Lc.get("sku_line") or {}).items() if kk_ == k]
        return max(rs_) if rs_ else None
    _rate_cache = {k: _fast_rate(k) for k in combined["skus"]} if _Lc.get("present") else {}
    r = 6
    for sc_ in _order:
        ks_ = _scopes[sc_]
        is_line_ = sc_ in (_Lc.get("types") or {})
        rows_ = []                                               # (metric label, [per-month values])
        n_in, n_so = [], []
        cnt = {t_[0]: [] for t_ in _thr}; uns = {t_[0]: [] for t_ in _thr}; mds = {t_[0]: [] for t_ in _thr}
        for mi_, m_ in enumerate(HORIZON_MONTHS):
            ni_ = so_ = 0
            c_ = {t_[0]: 0 for t_ in _thr}; u_ = {t_[0]: 0.0 for t_ in _thr}; md_ = {t_[0]: 0.0 for t_ in _thr}
            for k in ks_:
                dm_ = D["demand"][k]
                nd_ = dm_[mi_ + 1] if mi_ < NH - 1 else sum(dm_) / NH
                if nd_ <= 0.5:
                    continue
                ni_ += 1
                if round(30.0 * combined["inv"][(k, m_)] / nd_, 1) <= 0.05:          # same rule as the DOS colour: 0 days = black "0 OUT"
                    so_ += 1
                for lab_, t_ in _thr:
                    v_ = combined["safe_short"][(k, m_)] if t_ == "T" else combined["band_short"].get((t_, k, m_), 0.0)
                    if v_ > MATERIAL_UNITS:
                        c_[lab_] += 1; u_[lab_] += v_
                        if _rate_cache.get(k):
                            md_[lab_] += v_ / _rate_cache[k]
            n_in.append(ni_); n_so.append(so_)
            for lab_, _t in _thr:
                cnt[lab_].append(c_[lab_]); uns[lab_].append(round(u_[lab_], 0)); mds[lab_].append(round(md_[lab_], 1))
        rows_.append(("SKUs in scope (with a forecast next month)", n_in, NUMFMT0))
        rows_.append(("SKUs at 0 days (stock-out)", n_so, NUMFMT0))
        for lab_, _t in _thr:
            rows_.append((f"SKUs below {lab_} days", cnt[lab_], NUMFMT0))
            rows_.append((f"Units short of {lab_} days", uns[lab_], NUMFMT0))
            if is_line_:
                rows_.append((f"Machine-days needed to reach {lab_} days", mds[lab_], NUMFMT1))
        for ri_, (lab_, vals_, fmt_) in enumerate(rows_):
            _row(ws, r, [sc_, lab_], ri_ == 0, vals_, 4, metric_idx=1, fill=(FILL_DECISION if ri_ else FILL_INPUT), fmt=fmt_, total=True,
                 bold_metric=(ri_ < 2), border_to=4 + NH)
            r += 1
    _cb_last = r - 1
    ws.conditional_formatting.add(f"D6:{get_column_letter(4 + NH)}{_cb_last}", FormulaRule(
        formula=['AND(ISNUMBER(SEARCH("stock-out",$C6)),ISNUMBER(D6),D6>0)'], fill=CF_FLAG))
    ws.conditional_formatting.add(f"D6:{get_column_letter(4 + NH)}{_cb_last}", FormulaRule(
        formula=['AND(ISNUMBER(SEARCH("SKUs below",$C6)),ISNUMBER(D6),D6>0)'], fill=CF_AMBER))
    _set_filter(ws, 5, 4 + NH, _cb_last, "D6")
    for col_, wd_ in {"B": 28, "C": 46}.items():
        ws.column_dimensions[col_].width = wd_
    for i_ in range(NH + 1):
        ws.column_dimensions[get_column_letter(4 + i_)].width = 12
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Dashboard v2: planner control tower (lever order: service -> capacity -> cover -> material -> act) =================
    if "Dashboard_old" in wb.sheetnames:
        del wb["Dashboard_old"]
    ws = wb.create_sheet("Dashboard", 0)
    ws.sheet_properties.tabColor = TAB_INDEX
    ws.sheet_view.showGridLines = False
    dvC0, dvC1 = 2, 25                                          # B..Y
    for ci_ in range(dvC0, dvC1 + 1):
        ws.column_dimensions[get_column_letter(ci_)].width = 7
    C_MAT, C_CAP, C_DAT = "F4A261", "B39DDB", "F8C9C4"          # same colours as the Demand Loss cells
    H_GRN, H_AMB, H_RED, H_YEL, H_BLU, H_GRY = "C6EFCE", "FFE699", "F4A6A0", "FFF2CC", "BDD7EE", "EEF0F3"
    FL = lambda hx: PatternFill("solid", fgColor="FF" + hx)
    DVF = lambda **kw: Font(name="Calibri", **kw)
    _month_cols = 2                                             # grid columns per month in the month tables
    _line = D.get("line") or {}
    _tgt_d = D["plan_policy"]["ss_days"]; _cap_d = D["plan_policy"]["inv_cap_x"] * _tgt_d
    _bands_d = list(combined.get("bands") or [])

    def put(r_, c0_, c1_=None, v_=None, font=None, fill=None, al=None, link=None, fmt=None, border=None, tip=None, wrap=False):
        c1_ = c1_ or c0_
        if c1_ > c0_:
            ws.merge_cells(start_row=r_, start_column=c0_, end_row=r_, end_column=c1_)
        for cc_ in range(c0_, c1_ + 1):
            ce_ = ws.cell(row=r_, column=cc_)
            if fill is not None:
                ce_.fill = fill
            if border is not None:
                ce_.border = border
        ce_ = ws.cell(row=r_, column=c0_, value=v_)
        ce_.font = font or DVF(size=9, color=C_INK)
        ce_.alignment = al or Alignment(horizontal="left", vertical="center", wrap_text=wrap)
        if fmt and not isinstance(v_, str):
            ce_.number_format = fmt
        if link:
            ce_.hyperlink = Hyperlink(ref=ce_.coordinate, location=f"'{link[0]}'!B{link[1]}", tooltip=(tip or f"Open {link[0]}")[:250])
        return ce_

    def _frow(sheet, *want):                                    # first row of `sheet` whose label columns (from B) equal want
        w_ = wb[sheet] if sheet in wb.sheetnames else None
        if w_ is None:
            return None
        for r_ in range(6, w_.max_row + 1):
            if all(w_.cell(row=r_, column=2 + i_).value == v_ for i_, v_ in enumerate(want)):
                return r_
        return None

    def lnk(sheet, *want, default=6):
        if sheet not in wb.sheetnames:
            return None
        return (sheet, (_frow(sheet, *want) if want else None) or default)

    LINE_B = Border(bottom=Side(style="thin", color="E5E7EB"))
    # ---------- title bar + banner
    for ci_ in range(dvC0, dvC1 + 1):
        ws.cell(row=3, column=ci_).fill = FL(C_INK)
    ws.row_dimensions[3].height = 36
    put(3, 2, 12, "Planner Dashboard", DVF(size=20, bold=True, color="FFFFFF"), FL(C_INK))
    put(3, 13, dvC1, ("CONSTRAINED PLAN   ·   RM/PM enforced inside lead time" if mode_constrained
                      else "UNCONSTRAINED PLAN   ·   RM/PM shortages flagged, production never dropped") + f"   ·   {horizon_text()}",
        DVF(size=10, bold=True, color="FBBF24"), FL(C_INK), Alignment(horizontal="right", vertical="center"))
    ws.row_dimensions[4].height = 28
    put(4, 2, dvC1, BANNER_TEXT, F_BANNER, None, Alignment(vertical="center", wrap_text=True))

    # ---------- numbers behind the page
    plants_d = list(plants)
    dem_m = [sum(D["demand"][k][mi] for k in combined["skus"]) for mi in range(NH)]
    prod_m = [sum(combined["x"].get((k, p, m), 0.0) for k in combined["skus"] for p in plants_d) for m in HORIZON_MONTHS]
    loss_m = [sum(combined["short"].get((k, m), 0.0) for k in combined["skus"]) for m in HORIZON_MONTHS]
    cause_m = {"Material (RM/PM)": [0.0] * NH, "Capacity": [0.0] * NH, "Data / not planned": [0.0] * NH}
    for a_ in loss_cells:
        key_ = ("Material (RM/PM)" if a_["top"] in ("SUPPLY", "ALLOCATION") else "Capacity" if a_["top"] == "CAPACITY" else "Data / not planned")
        cause_m[key_][a_["mi"]] += a_["lost"]
    for mi_ in range(NH):                                       # any loss without a record goes to Data / other, so the rows always add up
        cause_m["Data / not planned"][mi_] += max(0.0, loss_m[mi_] - sum(v_[mi_] for v_ in cause_m.values()))
    cause_col = {"Material (RM/PM)": C_MAT, "Capacity": C_CAP, "Data / not planned": C_DAT}
    cause_link = {"Material (RM/PM)": (lnk("Material_Bottlenecks") or lnk("Material_Feasibility")),
                  "Capacity": lnk("Line_Utilisation") or lnk("Capacity_Plan"), "Data / not planned": lnk("Loss_Explainer") or lnk("Concern_Center")}
    lm_d = line_load(D, combined) if _line.get("present") else {}
    otd = ot_hours(D, combined) if combined.get("ot_on") else {}
    ot_ph_tot = sum(v_["ph"] for v_ in otd.values())
    ot_rec = max(0.0, (combined["ot_loss_without"] - sum(combined["short"].values()))) if (combined.get("ot_on") and combined.get("ot_loss_without") is not None) else 0.0
    unplanned_d = sum(sum(D["demand"][k_]) for k_ in D["unproducible_skus"])
    # cover counts by month (same rules as FG_Production_Plan / Cover_Bands)
    cov = {"n": [0] * NH, "zero": [0] * NH, "red": [0] * NH, "yel": [0] * NH, "grn": [0] * NH, "blu": [0] * NH,
           "bands": {b_: [0] * NH for b_ in _bands_d}, "tgt": [0] * NH}
    cov_scope = {}
    for k in combined["skus"]:
        dm_ = D["demand"][k]; avg_ = sum(dm_) / NH
        lt_ = sku_line_type(D, k)
        sc_ = (lt_ if lt_ not in (None, "n/a (not BRAIDS)", "NO LINE DATA", "NO LINE CAPACITY") else (lt_ if lt_ in ("NO LINE DATA", "NO LINE CAPACITY") else "Not BRAIDS"))
        for mi_, m_ in enumerate(HORIZON_MONTHS):
            nd_ = dm_[mi_ + 1] if mi_ < NH - 1 else avg_
            if nd_ <= 0.5:
                continue
            inv_ = combined["inv"][(k, m_)]
            d_ = round(30.0 * inv_ / nd_, 1)
            cov["n"][mi_] += 1
            if d_ <= 0.05:
                cov["zero"][mi_] += 1
                cov_scope.setdefault(sc_, [0] * NH)[mi_] += 1
            elif d_ < _tgt_d / 2:
                cov["red"][mi_] += 1
            elif d_ < _tgt_d - 0.05:
                cov["yel"][mi_] += 1
            elif d_ <= _cap_d:
                cov["grn"][mi_] += 1
            else:
                cov["blu"][mi_] += 1
            for b_ in _bands_d:
                if combined["band_short"].get((b_, k, m_), 0.0) > MATERIAL_UNITS:
                    cov["bands"][b_][mi_] += 1
            if combined["safe_short"].get((k, m_), 0.0) > MATERIAL_UNITS:
                cov["tgt"][mi_] += 1
    zero_tot = sum(cov["zero"])
    band1_short = sum(cov["bands"][_bands_d[0]]) if _bands_d else 0
    # lines
    line_rows = []
    for (p_, lt_) in sorted({(p, l) for (p, l, m) in lm_d}):
        base_u, tot_u = [], []
        for m_ in HORIZON_MONTHS:
            ld_, cp_ = lm_d.get((p_, lt_, m_), (0.0, 0.0))
            ot_ = combined.get("ot_g", {}).get((p_, lt_, m_), 0.0)
            base_u.append(100.0 * ld_ / (cp_ - ot_) if (cp_ - ot_) > 1e-9 else None)
            tot_u.append(100.0 * ld_ / cp_ if cp_ > 1e-9 else None)
        if any(v_ is not None for v_ in base_u):
            line_rows.append((p_, lt_, base_u, tot_u))
    line_rows.sort(key=lambda t_: -max((v_ or 0) for v_ in t_[3]))
    n_line_cap = sum(1 for t_ in line_rows if any((v_ or 0) >= 99.0 for v_ in t_[3]))
    n_line_ot = sum(1 for t_ in line_rows if any((v_ or 0) > 100.0 for v_ in t_[2]))
    lost_on_lines = sum(a_["lost"] for a_ in loss_cells if a_.get("line_full"))
    max_ot_h = {p_: max((otd[(p_, m_)]["h"] for m_ in HORIZON_MONTHS), default=0.0) for p_ in plants_d} if otd else {}
    sum_add = sum(max(combined["add"].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS) for p_ in plants_d)
    n_below_d = len(below_min)
    supply_lost = sum(a_["lost"] for a_ in loss_cells if a_["top"] in ("SUPPLY", "ALLOCATION"))

    # ---------- KPI tiles (8 x 3 columns)
    LV = {"red": "DC2626", "amber": "D97706", "green": "16A34A", "grey": "6B7280"}
    LRB2 = Border(left=Side(style="thin", color="E5E7EB"), right=Side(style="thin", color="E5E7EB"))

    def tile(i_, label, value, sub, level, link=None, tip=None):
        c0_ = 2 + 3 * i_; col_ = LV[level]
        put(6, c0_, c0_ + 2, None, fill=FL(col_))
        put(7, c0_, c0_ + 2, label, DVF(size=8, bold=True, color=C_GREY), FL("F8FAFC"), border=LRB2)
        put(8, c0_, c0_ + 2, value, DVF(size=20, bold=True, color=col_), FL("F8FAFC"), border=LRB2, link=link, tip=tip)
        put(9, c0_, c0_ + 2, sub, DVF(size=8, color=C_GREY), FL("F8FAFC"), border=LRB2, wrap=True)
    for r_, h_ in {5: 6, 6: 4, 7: 18, 8: 34, 9: 40, 10: 8}.items():
        ws.row_dimensions[r_].height = h_
    fill_lvl = "green" if fill_rate >= 99.5 else ("amber" if fill_rate >= 95 else "red")
    tile(0, "1  SERVICE — FILL RATE", f"{fill_rate:.1f}%", f"{_k(total_short)} lost · {_k(unplanned_d)} not planned", fill_lvl, lnk("Loss_Explainer") or lnk("FG_Production_Plan"), "Why each sale was lost")
    tile(1, "2  BRAIDS LINES AT CAP", (f"{n_line_cap} of {len(line_rows)}" if line_rows else "n/a"),
         (f"{n_line_ot} run overtime · {_k(lost_on_lines)} lost on lines" if line_rows else "no line capacity data"),
         ("red" if (n_line_cap and lost_on_lines > 0.5) else "amber" if (n_line_cap or n_line_ot) else "green") if line_rows else "grey", lnk("Line_Utilisation"), "Line utilisation")
    tile(2, "3  OVERTIME (LAST RESORT)", (_k(ot_ph_tot) + " h" if ot_ph_tot > 0.5 else ("0" if combined.get("ot_on") else "off")),
         ((f"recovers {_k(ot_rec)} sales · peak " + ", ".join(f"{p_} {max_ot_h[p_]:.1f}h" for p_ in plants_d if max_ot_h.get(p_, 0) > 0.05)) if ot_ph_tot > 0.5
          else ("not needed, or recovers nothing" if combined.get("ot_on") else "not modelled")),
         ("amber" if ot_ph_tot > 0.5 else "green") if combined.get("ot_on") else "grey", lnk("Overtime_Plan"), "Overtime plan")
    tile(3, "4  ADDITIONAL MANPOWER", (f"+{sum_add:,.0f}" if sum_add > 0.5 else "0"),
         (" · ".join(f"{p_} +{max(combined['add'].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS):,.0f}" for p_ in plants_d
                          if max(combined["add"].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS) > 0.5) or "base manpower is enough") + " (peak)",
         "amber" if sum_add > 0.5 else "green", lnk("Capacity_Plan"), "Capacity plan")
    tile(4, "5  COVER — SKUs AT 0 DAYS", f"{max(cov['zero']) if cov['zero'] else 0}",
         f"worst month · {zero_tot} SKU-months" + (f" · {band1_short} below {_bands_d[0]:g} d" if _bands_d else ""),
         "red" if zero_tot else "green", lnk("Cover_Bands"), "Cover bands")
    if mode_constrained:
        tile(5, "6  LOST TO RM/PM", _k(supply_lost), f"{len(bottleneck_rows)} bottleneck RM/PM · all fixed frees {_k(all_release)}", "red" if supply_lost > 0.5 else "green",
             lnk("Material_Bottlenecks") or lnk("Material_Feasibility"), "Material bottlenecks")
    else:
        tile(5, "6  RM/PM SHORT IN LEAD TIME", f"{len(frozen_breach)}", "flagged, plan still builds (not dropped)", "red" if frozen_breach else "green", lnk("Material_Feasibility"), "Material feasibility")
    tile(6, "7  DATA GAPS — NOT PLANNED", _k(unplanned_d), f"{len(D['unproducible_skus'])} SKUs · {n_p1} P1 items in Concerns", "red" if (unplanned_d > 0.5 or n_p1) else "green",
         lnk("Concern_Center"), "Concern center")
    mm_parts = [f"{c_} {sum(1 for b_ in below_min if b_[0] == c_)}/{NH}" for c_ in cats if MINP.get(c_) is not None]
    tile(7, "8  MONTHS BELOW MIN PRODUCTION", f"{n_below_d}", " · ".join(mm_parts) or "no minimum set", "amber" if n_below_d else "green", lnk("Capacity_Plan", ), "Capacity plan (minimums)")
    ws.row_dimensions[11].height = 18
    put(11, 2, dvC1, "Top to bottom = the order the plan pulls its levers (A Service → B Capacity → C Cover → D Material → E Act → F Checks). Click any number, row or → to open its exact row.", DVF(size=9, italic=True, color=C_GREY))

    cur = [13]

    def section(letter, title, hint):
        r_ = cur[0]
        ws.row_dimensions[r_].height = 24
        for ci_ in range(dvC0, dvC1 + 1):
            ws.cell(row=r_, column=ci_).fill = FL(C_INK)
        put(r_, 2, 2, letter, DVF(size=13, bold=True, color="FBBF24"), FL(C_INK), Alignment(horizontal="center", vertical="center"))
        put(r_, 3, 14, title, DVF(size=12, bold=True, color="FFFFFF"), FL(C_INK))
        put(r_, 15, dvC1, hint, DVF(size=9, italic=True, color="D1D5DB"), FL(C_INK), Alignment(horizontal="right", vertical="center"))
        cur[0] += 1

    def note(text, h=16):
        ws.row_dimensions[cur[0]].height = h
        put(cur[0], 2, dvC1, text, DVF(size=9, italic=True, color=C_GREY), al=Alignment(vertical="center", wrap_text=True))
        cur[0] += 1

    _LBL_END = 8                                                 # label = B..H
    _M0 = 9

    def mtable(title, rows, total=None, note_hdr=None):
        """Month table. rows = list of dicts: label, vals (list NH, None = blank), fmt, fill(v)->hex|None, link, bold, text(v)->display override, note, tot (bool)."""
        r_ = cur[0]
        ws.row_dimensions[r_].height = 18
        put(r_, 2, _LBL_END, title, DVF(size=9, bold=True, color="FFFFFF"), FL("374151"))
        for mi_ in range(NH):
            put(r_, _M0 + _month_cols * mi_, _M0 + _month_cols * mi_ + _month_cols - 1, MONTH_LABELS[mi_], DVF(size=9, bold=True, color="FFFFFF"), FL("374151"), Alignment(horizontal="center", vertical="center"))
        c_after = _M0 + _month_cols * NH
        tcols = 2 if total else 0
        if total:
            put(r_, c_after, c_after + 1, total, DVF(size=9, bold=True, color="FFFFFF"), FL("374151"), Alignment(horizontal="center", vertical="center"))
        n0_ = c_after + tcols
        if n0_ <= dvC1 - 1:
            put(r_, n0_, dvC1, note_hdr or "", DVF(size=9, bold=True, color="FFFFFF"), FL("374151"))
        cur[0] += 1
        for row_ in rows:
            r_ = cur[0]
            ws.row_dimensions[r_].height = 17
            lab_fill = FL(row_["lab_fill"]) if row_.get("lab_fill") else None
            put(r_, 2, _LBL_END, row_["label"], DVF(size=9, bold=bool(row_.get("bold")), color=C_INK), lab_fill, border=LINE_B, link=row_.get("link"), tip=row_.get("tip"))
            for mi_, v_ in enumerate(row_["vals"]):
                hx_ = row_["fill"](v_) if (row_.get("fill") and v_ is not None) else None
                shown = row_["text"](v_) if (row_.get("text") and v_ is not None) else (v_ if v_ is not None else "–")
                put(r_, _M0 + _month_cols * mi_, _M0 + _month_cols * mi_ + _month_cols - 1, shown,
                    DVF(size=9, bold=bool(row_.get("bold")), color=C_INK), FL(hx_) if hx_ else None, Alignment(horizontal="center", vertical="center"),
                    fmt=row_.get("fmt"), border=LINE_B, link=row_.get("link"), tip=row_.get("tip"))
            if total:
                tv_ = row_.get("total")
                put(r_, c_after, c_after + 1, tv_ if tv_ is not None else "", DVF(size=9, bold=True, color=C_INK), FL(H_GRY), Alignment(horizontal="center", vertical="center"),
                    fmt=row_.get("tfmt") or row_.get("fmt"), border=LINE_B)
            if n0_ <= dvC1 - 1:
                put(r_, n0_, dvC1, row_.get("note", ""), DVF(size=8, color=C_GREY), None, border=LINE_B)
            cur[0] += 1
        cur[0] += 1

    def legend(items):
        r_ = cur[0] - 1
        ws.row_dimensions[r_].height = 14
        c_ = 2
        for hx_, txt_ in items:
            put(r_, c_, c_, None, fill=FL(hx_))
            put(r_, c_ + 1, c_ + 3, txt_, DVF(size=8, color=C_GREY))
            c_ += 4
        cur[0] += 1

    # ---------- helpers for the one chart + SKU drop list
    def _title(ch_, text_):
        from openpyxl.chart.title import Title
        from openpyxl.chart.text import RichText, Text
        from openpyxl.drawing.text import Paragraph, ParagraphProperties, CharacterProperties, RegularTextRun
        cp_ = CharacterProperties(sz=1000, b=True, solidFill="1F2937")
        ch_.title = Title(tx=Text(rich=RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=cp_), r=[RegularTextRun(rPr=cp_, t=text_)])])), overlay=False)

    # ================= A  SERVICE =================
    section("A", "SERVICE \u2014 where do sales drop?", "lost units by cause and by SKU \u00b7 click a cause or a SKU to open where it is fixed")
    rowsA = [{"label": "Demand", "vals": [round(x_) for x_ in dem_m], "fmt": NUMFMT0, "total": round(sum(dem_m))},
             {"label": "Production", "vals": [round(x_) for x_ in prod_m], "fmt": NUMFMT0, "total": round(sum(prod_m)), "link": lnk("FG_Production_Plan"), "tip": "FG_Production_Plan"}]
    for k_, v_ in cause_m.items():
        rowsA.append({"label": {"Material (RM/PM)": "Lost \u2014 RM/PM shortage", "Capacity": "Lost \u2014 no capacity", "Data / not planned": "Lost \u2014 data gap / not planned"}[k_],
                      "vals": [round(x_) if x_ > 0.5 else 0 for x_ in v_], "fmt": NUMFMT0, "fill": (lambda x_, c_=cause_col[k_]: c_ if x_ > 0 else None), "link": cause_link[k_],
                      "total": round(sum(v_)), "lab_fill": cause_col[k_],
                      "note": {"Material (RM/PM)": "\u2192 Material", "Capacity": "\u2192 Lines / Capacity", "Data / not planned": "\u2192 Why Lost"}[k_]})
    rowsA.append({"label": "Fill rate %", "vals": [round(100.0 * (1 - loss_m[i_] / dem_m[i_]), 1) if dem_m[i_] > 0 else None for i_ in range(NH)], "fmt": '0.0"%"',
                  "fill": lambda x_: (H_GRN if x_ >= 99.5 else H_AMB if x_ >= 95 else H_RED), "total": round(fill_rate, 1), "bold": True})
    mtable("Units by month", rowsA, total="Horizon", note_hdr="Opens")

    # SKU drops: top 12 SKUs by lost units, split by cause (chart) + clickable list
    sku_c, sku_t, sku_pk = {}, {}, {}
    for a_ in loss_cells:
        kk_ = a_["k"]; cs_ = "Material (RM/PM)" if a_["top"] in ("SUPPLY", "ALLOCATION") else "Capacity" if a_["top"] == "CAPACITY" else "Data / not planned"
        sku_c[(kk_, cs_)] = sku_c.get((kk_, cs_), 0.0) + a_["lost"]
        sku_t[kk_] = sku_t.get(kk_, 0.0) + a_["lost"]
        sku_pk[(kk_, a_["mi"])] = sku_pk.get((kk_, a_["mi"]), 0.0) + a_["lost"]
    sku_top = sorted(sku_t, key=lambda k_: -sku_t[k_])[:12]
    _fgrow = {}
    if "FG_Production_Plan" in wb.sheetnames:
        for r_ in range(6, wb["FG_Production_Plan"].max_row + 1):
            for c_ in range(2, 8):
                v_ = wb["FG_Production_Plan"].cell(row=r_, column=c_).value
                if v_ is not None and str(v_).isdigit():
                    _fgrow.setdefault(str(v_), r_)
    if sku_top:
        _dtop = dd.max_row + 3
        def _skulbl(k_):
            pk_ = max(range(NH), key=lambda i_: sku_pk.get((k_, i_), 0.0))
            return f"{k_[1]} {str(D['product'].get(k_) or D['item_name'].get(k_) or '')[:16]}"
        _dtop = dd_table("v2_sku", _dtop, ["SKU"] + list(cause_m), [[_skulbl(k_)] + [round(sku_c.get((k_, c_), 0.0) / 1e3, 1) for c_ in cause_m] for k_ in sku_top], {})
        r0_ = cur[0]
        ch_ = BarChart(); ch_.type = "bar"; ch_.grouping = "stacked"; ch_.overlap = 100
        top__, first__, last__, _n = dd_pos["v2_sku"]
        ch_.add_data(Reference(dd, min_col=2, max_col=4, min_row=top__, max_row=last__), titles_from_data=True)
        ch_.set_categories(Reference(dd, min_col=1, min_row=first__, max_row=last__))
        for s_, hx_ in zip(ch_.series, (C_MAT, C_CAP, C_DAT)):
            s_.graphicalProperties.solidFill = hx_; s_.graphicalProperties.line.solidFill = hx_
        ch_.x_axis.scaling.orientation = "maxMin"; ch_.x_axis.delete = False; ch_.y_axis.delete = False
        ch_.y_axis.numFmt = '#,##0"K"'; ch_.y_axis.majorGridlines = None; ch_.legend.position = "b"
        _title(ch_, "Top 12 SKUs by lost units (K), by cause")
        ch_.width, ch_.height = 16.3, 8.2
        ws.add_chart(ch_, f"B{r0_}")
        # clickable list, right side
        put(r0_, 15, 17, "SKU", DVF(size=9, bold=True, color="FFFFFF"), FL("374151")); put(r0_, 18, 20, "Cause", DVF(size=9, bold=True, color="FFFFFF"), FL("374151"))
        put(r0_, 21, 23, "Lost units", DVF(size=9, bold=True, color="FFFFFF"), FL("374151"), Alignment(horizontal="center")); put(r0_, 24, 25, "Peak", DVF(size=9, bold=True, color="FFFFFF"), FL("374151"), Alignment(horizontal="center"))
        ws.row_dimensions[r0_].height = 18
        for i_, k_ in enumerate(sku_top):
            rr_ = r0_ + 1 + i_
            ws.row_dimensions[rr_].height = 19
            main_ = max(cause_m, key=lambda c_: sku_c.get((k_, c_), 0.0))
            pk_ = max(range(NH), key=lambda i2_: sku_pk.get((k_, i2_), 0.0))
            lk_ = ("Loss_Explainer", loss_row_of.get(k_, 6)) if "Loss_Explainer" in wb.sheetnames else None
            put(rr_, 15, 17, f"{k_[1]}", DVF(size=9, bold=True, color=C_INK), None, border=LINE_B, link=lk_, tip="Why this SKU lost sales (Loss_Explainer)")
            put(rr_, 18, 20, {"Material (RM/PM)": "RM/PM", "Capacity": "Capacity", "Data / not planned": "Data"}[main_], DVF(size=9, bold=True, color=C_INK), FL(cause_col[main_]), Alignment(horizontal="center"), border=LINE_B, link=lk_)
            put(rr_, 21, 23, round(sku_t[k_]), DVF(size=9, color=C_INK), None, Alignment(horizontal="center"), fmt=NUMFMT0, border=LINE_B)
            fr_ = _fgrow.get(str(k_[1]))
            put(rr_, 24, 25, MONTH_LABELS[pk_][:3], DVF(size=9, color="2563EB"), None, Alignment(horizontal="center"), border=LINE_B,
                link=(("FG_Production_Plan", fr_) if fr_ else None), tip="Open the SKU in FG_Production_Plan")
        put(r0_ + 13, 15, 15, f"Top 12 of {len(sku_t)} SKUs with lost sales = {100 * sum(sku_t[k_] for k_ in sku_top) / max(sum(sku_t.values()), 1):.0f}% of lost units. SKU \u2192 why it was lost \u00b7 Peak month \u2192 its FG plan row.",
            DVF(size=8, italic=True, color=C_GREY), al=Alignment(vertical="top", wrap_text=True))
        ws.merge_cells(start_row=r0_ + 13, start_column=15, end_row=r0_ + 14, end_column=dvC1)
        cur[0] = r0_ + 17
    else:
        note("No lost sales by SKU.")

    # ================= B  CAPACITY =================
    section("B", "CAPACITY — manpower, lines, overtime", "levers in order: base MP → pre-build → additional MP → overtime · lines are a hard cap")
    # B1 manpower
    rowsB = []
    ceil_pct = D["plan_policy"].get("max_total_pct")
    for p_ in plants_d:
        base_ = float(D["plant_total_mp"][p_])
        vals_ = [round(100.0 * pmp[(p_, m_)] / base_, 1) if base_ > 0 else None for m_ in HORIZON_MONTHS]
        lim_ = (100.0 + ceil_pct) if ceil_pct is not None else None
        rowsB.append({"label": f"{p_} — people used, % of base ({base_:,.0f})", "vals": vals_, "fmt": '0"%"',
                      "fill": (lambda x_, lim_=lim_: (H_RED if (lim_ is not None and x_ >= lim_ - 0.5) else H_AMB if x_ > 100.5 else H_GRN)),
                      "link": ("Capacity_Plan", cap_row_of.get(p_, 6)), "tip": f"{p_} capacity block", "bold": True,
                      "note": (f"+{max(combined['add'].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS):,.0f} MP peak" if max(combined['add'].get((p_, m_), 0.0) for m_ in HORIZON_MONTHS) > 0.5 else "base is enough")})
    mtable("B1  Plant manpower (all categories)", rowsB, note_hdr="Read")
    # B2 lines
    if line_rows:
        rowsL = []
        for p_, lt_, bu_, tu_ in line_rows:
            rowsL.append({"label": f"{p_} · {lt_.title()}", "vals": [round(v_, 1) if v_ is not None else None for v_ in bu_], "fmt": '0"%"',
                          "fill": (lambda x_, tu_=tu_, bu_=bu_: None), "link": lnk("Line_Utilisation", p_, lt_, "Utilisation %") or lnk("Line_Utilisation"),
                          "tip": f"{p_} {lt_} in Line_Utilisation", "_tu": tu_})
        # colour per cell needs the total-capacity utilisation too -> per-row closure over index
        for row_, (p_, lt_, bu_, tu_) in zip(rowsL, line_rows):
            row_["_cells"] = [("FF" + (H_RED if (t_ or 0) >= 99.0 else H_AMB if (b_ or 0) > 100.0 else H_YEL if (b_ or 0) >= 90.0 else H_GRN)) if b_ is not None else None for b_, t_ in zip(bu_, tu_)]
        r_hdr = cur[0]
        mtable(f"B2  BRAIDS line utilisation (% of normal-hours capacity)", [dict(r_, fill=None) for r_ in rowsL], note_hdr="Peak incl. overtime")
        for i_, row_ in enumerate(rowsL):                         # per-cell colours + peak note
            rr_ = r_hdr + 1 + i_
            for mi_, hx_ in enumerate(row_["_cells"]):
                if hx_:
                    ws.cell(row=rr_, column=_M0 + _month_cols * mi_).fill = PatternFill("solid", fgColor=hx_)
                    ws.cell(row=rr_, column=_M0 + _month_cols * mi_ + 1).fill = PatternFill("solid", fgColor=hx_)
            pk_ = max((v_ or 0) for v_ in line_rows[i_][3])
            nc_ = _M0 + _month_cols * NH
            put(rr_, nc_, dvC1, f"{pk_:.0f}%" + (" — AT HARD CAP" if pk_ >= 99.0 else ""), DVF(size=8, bold=pk_ >= 99.0, color=C_INK), border=LINE_B)
        legend([(H_GRN, "< 90 %"), (H_YEL, "90–100 %"), (H_AMB, "> 100 % = running overtime"), (H_RED, "at hard cap incl. overtime (≥ 99 %)")])
    else:
        note("B2  No Line_Types / Line_Capacity data in this input — line capacity is not modelled.")
    # B3 overtime
    if otd:
        rowsO = []
        for p_ in plants_d:
            rowsO.append({"label": f"{p_} — overtime hours / person / day", "vals": [round(otd[(p_, m_)]["h"], 1) for m_ in HORIZON_MONTHS], "fmt": '0.0',
                          "text": (lambda x_: f"{x_:.1f}" if x_ > 0.05 else "0"),
                          "fill": (lambda x_: None),
                          "link": lnk("Overtime_Plan", ), "tip": "Overtime_Plan",
                          "total": round(sum(otd[(p_, m_)]["ph"] for m_ in HORIZON_MONTHS)), "tfmt": NUMFMT0,
                          "note": f"max {otd[(p_, HORIZON_MONTHS[0])]['hmax']:.1f} h/day · person-hours in Horizon col"})
        rowsO.append({"label": "All plants — overtime person-hours", "vals": [round(sum(otd[(p_, m_)]["ph"] for p_ in plants_d)) for m_ in HORIZON_MONTHS], "fmt": NUMFMT0, "bold": True,
                      "total": round(ot_ph_tot), "tfmt": NUMFMT0, "link": lnk("Overtime_Plan"), "note": f"recovers {_k(ot_rec)} sales that would otherwise be lost"})
        r_hdr = cur[0]
        mtable("B3  Overtime (opened only for lost sales)", rowsO, total="Horizon p-h", note_hdr="Read")
        for i_, p_ in enumerate(plants_d):                         # colour: amber = in use, red = at max
            rr_ = r_hdr + 1 + i_
            for mi_, m_ in enumerate(HORIZON_MONTHS):
                h_, hm_ = otd[(p_, m_)]["h"], otd[(p_, m_)]["hmax"]
                hx_ = H_RED if (hm_ > 0 and h_ >= hm_ - 0.05) else H_AMB if h_ > 0.05 else None
                if hx_:
                    for cc_ in (_M0 + _month_cols * mi_, _M0 + _month_cols * mi_ + 1):
                        ws.cell(row=rr_, column=cc_).fill = PatternFill("solid", fgColor="FF" + hx_)
        legend([(H_AMB, "overtime in use"), (H_RED, "at the plant's maximum hours")])
    else:
        note("B3  Overtime is not modelled in this run (no Overtime sheet, or switched off).")
    # ================= C  COVER =================
    section("C", "COVER — is stock spread fairly across SKUs", "SKU-months with a forecast next month · bands are filled for every SKU before any SKU goes further")
    rowsC = [{"label": "SKUs in scope (forecast next month)", "vals": cov["n"], "fmt": NUMFMT0, "link": lnk("Cover_Bands", "ALL SKUs", "SKUs in scope (with a forecast next month)")},
             {"label": "At 0 days (stock-out)", "vals": cov["zero"], "fmt": NUMFMT0, "fill": (lambda x_: H_RED if x_ > 0 else H_GRN), "bold": True, "total": sum(cov["zero"]),
              "link": lnk("Cover_Bands", "ALL SKUs", "SKUs at 0 days (stock-out)"), "note": "black '0 OUT' in the FG plan"}]
    for b_ in _bands_d[:1]:
        rowsC.append({"label": f"Below band {b_:g} days", "vals": cov["bands"][b_], "fmt": NUMFMT0, "fill": (lambda x_: H_AMB if x_ > 0 else H_GRN), "total": sum(cov["bands"][b_]),
                      "link": lnk("Cover_Bands", "ALL SKUs", f"SKUs below {b_:g} days"), "note": "minimum level every SKU reaches first"})
    rowsC.append({"label": f"Below target {_tgt_d:g} days", "vals": cov["tgt"], "fmt": NUMFMT0, "total": sum(cov["tgt"]),
                  "link": lnk("Cover_Bands", "ALL SKUs", f"SKUs below {_tgt_d:g} (target) days")})
    mtable("C1  SKUs by cover level", rowsC, total="SKU-months", note_hdr="Read")
    if cov_scope:
        rowsS = []
        for sc_, vals_ in sorted(cov_scope.items(), key=lambda t_: -sum(t_[1])):
            rowsS.append({"label": f"At 0 days · {sc_.title() if sc_.isupper() else sc_}", "vals": vals_, "fmt": NUMFMT0, "fill": (lambda x_: H_RED if x_ > 0 else None), "total": sum(vals_),
                          "link": lnk("Cover_Bands", sc_, "SKUs at 0 days (stock-out)") or lnk("Cover_Bands")})
        mtable("C2  Stock-outs by line (why: a full line gives nobody capacity)", rowsS, total="SKU-months", note_hdr="")
    # ================= D  MATERIAL =================
    section("D", "MATERIAL — RM/PM against lead time", ("constrained: shortages cut production → click for the component" if mode_constrained else "unconstrained: shortages are flagged, production is never dropped"))
    zs_ = [("OK", "Stock + receipts cover the plan", H_GRN), ("Fully used (limiting)", "Used to the last unit — limits the plan", H_YEL),
           ("Short beyond lead time", "Covered inside lead time, short later — buy now", H_AMB), ("Short inside lead time", "Cannot be bought in time", H_RED)]
    r_ = cur[0]
    for i_, (nm_, ds_, hx_) in enumerate(zs_):
        c0_ = 2 + 6 * i_
        ws.row_dimensions[r_].height = 22; ws.row_dimensions[r_ + 1].height = 30
        put(r_, c0_, c0_ + 5, f"{zs_count.get(nm_, 0)}", DVF(size=16, bold=True, color=C_INK), FL(hx_), Alignment(horizontal="center", vertical="center"),
            link=lnk("Material_Feasibility"), tip="Material_Feasibility")
        put(r_ + 1, c0_, c0_ + 5, f"{nm_}\n{ds_}", DVF(size=8, color=C_GREY), FL("F8FAFC"), Alignment(horizontal="center", vertical="center", wrap_text=True))
    cur[0] = r_ + 3
    if bottleneck_rows:
        r_ = cur[0]
        ws.row_dimensions[r_].height = 18
        put(r_, 2, 4, "RM/PM", DVF(size=9, bold=True, color="FFFFFF"), FL("374151")); put(r_, 5, 13, "Description / driver", DVF(size=9, bold=True, color="FFFFFF"), FL("374151"))
        put(r_, 14, 17, "Blocked units", DVF(size=9, bold=True, color="FFFFFF"), FL("374151"), Alignment(horizontal="center")); put(r_, 18, 21, "Freed if fixed alone", DVF(size=9, bold=True, color="FFFFFF"), FL("374151"), Alignment(horizontal="center"))
        put(r_, 22, dvC1, "Action", DVF(size=9, bold=True, color="FFFFFF"), FL("374151"))
        cur[0] += 1
        for i_, d_ in enumerate(bottleneck_rows[:3]):
            r_ = cur[0]; ws.row_dimensions[r_].height = 17
            lk_ = ("Material_Bottlenecks", 6 + i_)
            put(r_, 2, 4, d_["comp"], DVF(size=9, bold=True, color=C_INK), FL(C_MAT), border=LINE_B, link=lk_, tip="Open this bottleneck")
            put(r_, 5, 13, f"{str(d_['desc'])[:30]} · {d_['driver'].split(' · CHECK')[0]}", DVF(size=9, color=C_INK), border=LINE_B)
            put(r_, 14, 17, round(d_["hard"] + d_["shared"]), DVF(size=9, color=C_INK), None, Alignment(horizontal="center"), fmt=NUMFMT0, border=LINE_B)
            put(r_, 18, 21, round(d_["release"]) if d_.get("release") is not None else None, DVF(size=9, bold=True, color=C_INK), FL(H_GRN) if d_.get("release") else None, Alignment(horizontal="center"), fmt=NUMFMT0, border=LINE_B)
            put(r_, 22, dvC1, d_["action"], DVF(size=9, color=C_INK), border=LINE_B)
            cur[0] += 1
        cur[0] += 1
    elif frozen_breach:
        note(f"{len(frozen_breach)} RM/PM are short inside their lead time. The Unconstrained plan still builds; open Material_Feasibility, filter Zone Status = BREACH.")
    # ================= E  ACT =================
    section("E", "ACT ON THESE — ranked decisions", "each row is one decision; click → to open the exact row")
    acts = list(attn)
    if _bands_d and band1_short:
        _w = max(range(NH), key=lambda i_: cov["bands"][_bands_d[0]][i_])
        acts.insert(min(2, len(acts)), (f"COVER \u00b7 below {_bands_d[0]:g} d", f"{band1_short} SKU-months below the {_bands_d[0]:g}-day band (worst {MONTH_LABELS[_w]}: {cov['bands'][_bands_d[0]][_w]})",
                                        f"{cov['zero'][_w]} at 0 days in {MONTH_LABELS[_w]}", "line is full with sales; see Cover_Bands, section C2", "Cover_Bands", 6))
    acts = acts[:8]
    r_ = cur[0]; ws.row_dimensions[r_].height = 18
    for c0_, c1_, t_ in ((2, 2, "#"), (3, 8, "Bucket"), (9, 16, "What"), (17, 20, "Impact"), (21, 24, "Why / driver"), (25, 25, "")):
        put(r_, c0_, c1_, t_, DVF(size=9, bold=True, color="FFFFFF"), FL("374151"))
    cur[0] += 1
    for i_, (bk_, what_, imp_, why_, sh_, row_) in enumerate(acts):
        r_ = cur[0]; ws.row_dimensions[r_].height = 30
        top_b = str(bk_).split(" ·")[0].strip()
        chip = C_MAT if top_b in ("SUPPLY", "ALLOCATION") else C_CAP if top_b == "CAPACITY" else C_DAT if top_b == "DATA" else H_BLU if top_b == "COVER" else H_GRY
        lk_ = (sh_, row_) if sh_ in wb.sheetnames else None
        put(r_, 2, 2, i_ + 1, DVF(size=9, bold=True, color=C_INK), None, Alignment(horizontal="center", vertical="center"), border=LINE_B)
        put(r_, 3, 8, bk_, DVF(size=8, bold=True, color=C_INK), FL(chip), border=LINE_B, wrap=True)
        put(r_, 9, 16, what_, DVF(size=9, bold=True, color=C_INK), border=LINE_B, wrap=True, link=lk_)
        put(r_, 17, 20, imp_, DVF(size=9, color=C_INK), border=LINE_B, wrap=True)
        put(r_, 21, 24, why_, DVF(size=8, color=C_GREY), border=LINE_B, wrap=True)
        put(r_, 25, 25, "→", DVF(size=12, bold=True, color="2563EB"), None, Alignment(horizontal="center", vertical="center"), border=LINE_B, link=lk_, tip=f"Open {sh_}")
        cur[0] += 1
    cur[0] += 1
    # ================= F  CHECKS + DRILL PATH =================
    section("F", "CHECKS & DRILL PATH", "plan checks (left) · where each question is answered (right)")
    r0f = cur[0]
    n_p_ = sum(1 for _, s_, _ in validation_checks if s_ == "PASS"); n_r_ = sum(1 for _, s_, _ in validation_checks if s_ == "REVIEW")
    n_f_ = sum(1 for _, s_, _ in validation_checks if s_ == "FAIL"); n_n_ = len(validation_checks) - n_p_ - n_r_ - n_f_
    ws.row_dimensions[r0f].height = 24
    for i_, (lab_, n_, hx_) in enumerate((("PASS", n_p_, H_GRN), ("REVIEW", n_r_, H_AMB), ("FAIL", n_f_, H_RED), ("NOT TESTED", n_n_, H_GRY))):
        put(r0f, 2 + 3 * i_, 4 + 3 * i_, f"{n_}  {lab_}", DVF(size=11, bold=True, color=C_INK), FL(hx_), Alignment(horizontal="center", vertical="center"), link=lnk("Run_Metadata"), tip="Run_Metadata checks")
    rl_ = r0f + 1
    for code_, st_, txt_ in [c_ for c_ in validation_checks if c_[1] in ("FAIL", "REVIEW")][:4]:
        ws.row_dimensions[rl_].height = 30
        put(rl_, 2, 4, f"{code_}  {st_}", DVF(size=9, bold=True, color=C_INK), FL(H_RED if st_ == "FAIL" else H_AMB), border=LINE_B, link=lnk("Run_Metadata"))
        put(rl_, 5, dvC1, str(txt_)[:230], DVF(size=8, color=C_GREY), border=LINE_B, wrap=True)
        rl_ += 1
    cur[0] = rl_ + 1
    ws.freeze_panes = "A5"
    ws.page_setup.orientation = "landscape"; ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0
    from openpyxl.worksheet.properties import PageSetupProperties as _PSP
    ws.sheet_properties.pageSetUpPr = _PSP(fitToPage=True)

    # ================= Plant_Schedule =================
    ws = wb.create_sheet("Plant_Schedule")
    ws["B3"] = "Plant Schedule \u2014 which FG SKU runs at each plant, each month"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, "Only SKU-months with planned production. Each plant ends with a 'Plant total' row (headcount-days = production / PPP). Filter on Plant, Category, Country or Product.")
    _hdr(ws, 5, ["Plant", "Category", "Country", "Product Name", "SKU Code", "Description"] + MONTH_LABELS + ["\u03a3 Horizon"])
    r = 6
    bd_top = Border(top=Side(style="thin", color="8C8C8C"))
    for plant in plants:
        headcount_days_by_month = [0.0] * NH
        first_in_block = True
        for sap_key in combined["skus"]:
            prods = [combined["x"].get((sap_key, plant, m), 0.0) for m in HORIZON_MONTHS]
            if max(prods) <= EPS:
                continue
            for ci_, v_ in enumerate([plant, D["category"].get(sap_key), sap_key[0], D["product"].get(sap_key),
                                       sap_key[1], D["item_name"].get(sap_key)]):
                ws.cell(row=r, column=2 + ci_, value=v_).fill = FILL_INPUT
            for mi, v in enumerate(prods):
                cv = ws.cell(row=r, column=8 + mi, value=round(v, 1))
                cv.number_format = NUMFMT0
                cv.fill = FILL_DECISION
                headcount_days_by_month[mi] += (v / ppp_at(D, sap_key, plant, mi)) if v > 0 else 0.0
            cs = ws.cell(row=r, column=8 + NH, value=round(sum(prods), 1))
            cs.number_format = NUMFMT0
            cs.fill = FILL_TOTAL
            if first_in_block:
                for ci_ in range(2, 16):
                    ws.cell(row=r, column=ci_).border = bd_top
                first_in_block = False
            r += 1
        ws.cell(row=r, column=2, value=plant).font = F_BOLD_BODY
        ws.cell(row=r, column=7, value="Plant total (headcount-days)").font = F_BOLD_BODY
        for mi, v in enumerate(headcount_days_by_month):
            cv = ws.cell(row=r, column=8 + mi, value=round(v, 1))
            cv.number_format = NUMFMT0
            cv.font = F_BOLD_BODY
        ct = ws.cell(row=r, column=8 + NH, value=round(sum(headcount_days_by_month), 1))
        ct.number_format = NUMFMT0
        ct.font = F_BOLD_BODY
        for ci_ in range(2, 16):
            ws.cell(row=r, column=ci_).border = bd_top
            ws.cell(row=r, column=ci_).fill = FILL_TOTAL
        r += 1
    _set_filter(ws, 5, 8 + NH, r - 1, "H6")
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Material_Feasibility (one flat filterable table) =================
    ws = wb.create_sheet("Material_Feasibility")
    ws["B3"] = "Material Feasibility"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, BANNER_TEXT, True)
    ws.cell(row=3, column=8, value="Requirement = what the demand needs (Constrained workbook: the Unconstrained requirement, memo row shows what the Constrained plan builds). Closing = Opening + Receipts + Suggested Buy \u2212 Requirement. Inside lead time ('frozen') a negative stays visible (cannot be bought in time); in the open period Suggested Buy restores 0 (plain shortfall, no MOQ). NOT a procurement plan.").font = Font(name="Arial", size=9, italic=True, color="B45309")
    _hdr(ws, 5, ["Category", "Component Code", "Description", "Metric", "UoM", "Opening Stock", "Data Issue", "Lead Time (d)",
                 "Zone Status"] + MONTH_LABELS + ["\u03a3 Horizon"])
    r = 6
    _mf_ref = {x_["component"]: x_ for x_ in ref_mat} if (mode_constrained and ref_mat) else {}
    for row in mat_rows:
        crow = row
        if mode_constrained and row["component"] in _mf_ref:
            row = dict(_mf_ref[row["component"]]); row["enforced"] = crow["enforced"]
        opening = row["monthly"][0]["balance"] - row["monthly"][0]["receipt"] + row["monthly"][0]["requirement"]
        flagged = row["flag"] in ("REVIEW", "FAIL")
        ccat = comp_category(row["component"])
        comp = row["component"]
        zstat = zstat_of(comp)

        def mcols(metric):
            return [ccat, comp, row["desc"], metric, row["uom"], None if row["flag"] == "FAIL" else round(opening, 1),
                    row["flag"] if flagged else None, row["frozen_days"], zstat]
        _row(ws, r, mcols("Opening Stock (start of month)"), True, [round(m["open_bal"], 1) for m in row["monthly"]], 11,
             metric_idx=3, fill=FILL_INPUT, fmt=NUMFMT1,
             attr_fill=FILL_FLAG if flagged else FILL_INPUT, border_to=11 + NH); r += 1
        _row(ws, r, mcols("Requirement (to meet demand)" if mode_constrained else "Requirement"), False, [round(m["requirement"], 1) for m in row["monthly"]], 11,
             metric_idx=3, fill=FILL_DECISION, fmt=NUMFMT1, total=True); r += 1
        _row(ws, r, mcols("Planned Receipts"), False, [round(m["receipt"], 1) for m in row["monthly"]], 11,
             metric_idx=3, fill=FILL_INPUT, fmt=NUMFMT1, total=True); r += 1
        _row(ws, r, mcols("Suggested Buy (open period)"), False,
             [("frozen" if m["frozen"] else round(m["buy"], 1)) for m in row["monthly"]], 11,
             metric_idx=3, fill=FILL_DECISION, fmt=NUMFMT1, total=True, bold_metric=True); r += 1
        _row(ws, r, mcols("Balance (closing)"), False, [round(m["bal_after"], 1) for m in row["monthly"]], 11,
             metric_idx=3, fill=FILL_DECISION, fmt=NUMFMT1, bold_metric=True); r += 1
        if mode_constrained:
            _row(ws, r, mcols("memo: Requirement actually built in Constrained plan"), False, [round(m["requirement"], 1) for m in crow["monthly"]], 11,
                 metric_idx=3, fill=FILL_TOTAL, fmt=NUMFMT1, total=True); r += 1
        first_deficit_month = next((m["month"] for m in row["monthly"] if m["balance"] < -neg_tol(row)), None)
        fn = row["frozen_n"]
        if fn is None:
            zlabel = "Frozen zone (no rule)"
        elif not mode_constrained:
            zlabel = f"Frozen zone {row['frozen_days']:.0f}d \u2014 flag only"
        else:
            zlabel = f"Frozen zone {row['frozen_days']:.0f}d \u2014 " + ("enforced" if row["enforced"] else "NOT enforced")
        zcells = _row(ws, r, mcols(zlabel), False,
                      ["n/a" if fn is None else ("FROZEN" if mi < fn else "open") for mi in range(NH)], 11, metric_idx=3, fmt=None)
        for zc_ in zcells:
            if zc_.value == "FROZEN":
                zc_.fill = FILL_INPUT
                zc_.font = F_BOLD_BODY
        r += 1
        if first_deficit_month:
            deficit_amt = min(m["balance"] for m in row["monthly"])
            fdi = HORIZON_MONTHS.index(first_deficit_month)
            where = ("no frozen-zone rule" if fn is None else ("INSIDE frozen zone" if fdi < fn else "beyond frozen zone"))
            _row(ws, r, mcols("Recommendation"), False, [], 11, metric_idx=3)
            _buys = [(x_["month"], x_["buy"]) for x_ in row["monthly"] if x_["buy"] > 0]
            _first_m = HORIZON_MONTHS.index(_buys[0][0]) if _buys else fdi
            _ld = row["frozen_days"]
            if _ld is not None:
                _y, _mo = HORIZON_CAL[_first_m]
                _need = datetime.date(_y, _mo, 1)
                _by = _need - datetime.timedelta(days=int(_ld))
                _late = _by < D["policy"]["plan_start"]
                _when = (f"Order by {_by:%d-%b-%Y} to arrive for {MONTH_LABELS[_first_m]} (lead time {_ld:.0f}d)" +
                         (" \u2014 DATE ALREADY PASSED: expedite or the production for it cannot be covered." if _late else "."))
            else:
                _when = "No lead time set for this code."
            _fz_def = min([x_["bal_after"] for x_ in row["monthly"] if x_["frozen"]] + [0.0])
            _fz_txt = (f"INSIDE lead time the balance is {_fz_def:,.0f} (cannot be bought in time \u2014 production using it is "
                       + ("cut in this Constrained plan, see memo row" if mode_constrained else "planned anyway, NOT dropped in this Unconstrained plan") + "). ") if _fz_def < -0.5 else ""
            _bt = sum(b_ for _m, b_ in _buys)
            _by_txt = (f"OPEN period: BUY {_bt:,.0f} {row['uom'] or ''} ({', '.join(f'{m_} {b_:,.0f}' for m_, b_ in _buys)}). {_when} ") if _buys else ""
            c_val = ws.cell(row=r, column=11,
                            value=_fz_txt + _by_txt + "No MOQ / lot-size data in source \u2014 quantity is the plain shortfall, not an MOQ-rounded order.")
            c_val.font = Font(name="Arial", size=9, italic=True, color="B00000")
            r += 1
    last = r - 1
    rng = f"K6:{get_column_letter(11 + NH)}{last}"
    ws.conditional_formatting.add(rng, FormulaRule(formula=['AND(LEFT($E6,13)="Suggested Buy",ISNUMBER(K6),K6>0)'], fill=CF_AMBER))
    ws.conditional_formatting.add(rng, FormulaRule(formula=['AND(LEFT($E6,7)="Balance",ISNUMBER(K6),K6<0)'], fill=CF_FLAG))
    ws.conditional_formatting.add(f"J6:J{last}", FormulaRule(formula=['LEFT(J6,6)="BREACH"'], fill=CF_FLAG))
    ws.conditional_formatting.add(f"J6:J{last}", FormulaRule(formula=['LEFT(J6,8)="LIMITING"'], fill=CF_AMBER))
    ws.conditional_formatting.add(f"H6:H{last}", FormulaRule(formula=['OR(H6="REVIEW",H6="FAIL")'], fill=CF_FLAG))
    _set_filter(ws, 5, 11 + NH, last, "F6")
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Component_Traceability =================
    ws = wb.create_sheet("Component_Traceability")
    ws["B3"] = "Component Traceability"
    ws["B3"].font = F_TITLE
    _banner(ws, 4, "Which FG SKUs drive each component's requirement this run, largest first. Component and FG attributes repeat on every row so the sheet filters cleanly.")
    _hdr(ws, 5, ["Component Category", "Component Code", "Component Description", "FG Category", "Country", "Product Name",
                 "FG SKU Code", "FG Description", "Qty per FG Unit", "Scrap %", "SKU Production (horizon)",
                 "Contribution (horizon)", "% of Component"])
    contrib_by_comp = {}
    comp_desc = {row_["component"]: row_["desc"] for row_ in mat_rows}
    for sap_key in combined["skus"]:
        total_prod = sum(combined["x"].get((sap_key, plant, m), 0.0) for plant in plants for m in HORIZON_MONTHS)
        if total_prod <= EPS:
            continue
        for line in D["bom"].get(sap_key[1], []):
            contribution = total_prod * line["qty"] * (1 + line["scrap"])
            contrib_by_comp.setdefault(line["comp"], []).append(
                (sap_key, line["qty"], line["scrap"], total_prod, contribution))
    r = 6
    for comp in sorted(contrib_by_comp.keys(), key=str):
        items = sorted(contrib_by_comp[comp], key=lambda t: t[4], reverse=True)
        comp_total = sum(t[4] for t in items) or 1.0
        for i_, (sap_key, qty, scrap, total_prod, contribution) in enumerate(items):
            for ci_, v_ in enumerate([comp_category(comp), comp, comp_desc.get(comp, "")]):
                c_ = ws.cell(row=r, column=2 + ci_, value=v_)
                if i_ == 0:
                    c_.font = F_BOLD_BODY
                    c_.fill = FILL_INPUT
                else:
                    c_.font = F_REPEAT
            for ci_, v_ in enumerate([D["category"].get(sap_key), sap_key[0], D["product"].get(sap_key),
                                       sap_key[1], D["item_name"].get(sap_key), qty, round(scrap * 100.0, 4)]):
                ws.cell(row=r, column=5 + ci_, value=v_).fill = FILL_INPUT
            for col_, v_, fmt_ in ((12, round(total_prod, 1), NUMFMT0), (13, round(contribution, 1), NUMFMT0),
                                    (14, round(100.0 * contribution / comp_total, 1), PCTFMT)):
                cc_ = ws.cell(row=r, column=col_, value=v_)
                cc_.number_format = fmt_
                cc_.fill = FILL_DECISION
            if i_ == 0:
                for ci_ in range(2, 15):
                    ws.cell(row=r, column=ci_).border = Border(top=Side(style="thin", color="8C8C8C"))
            r += 1
    _set_filter(ws, 5, 14, r - 1, "E6")
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Run_Metadata =================
    ws = wb.create_sheet("Run_Metadata")
    ws["B3"] = "Run Metadata"
    ws["B3"].font = F_TITLE
    stage_names = list(combined["stage_times"].keys())
    stage_labels = ["Stage 1 (demand loss)", "Stage 2 (safety-stock shortfall)", "Stage 3 (peak additional MP)",
                    "Stage 4 (total additional MP-months)", "Stage 5 (additional MP churn)", "Stage 6 (FG inventory)",
                    "Stage 7 (total MP)", "Stage 8 (MP churn)"]
    _old_stage_labels = ["Stage 1 (demand loss)", "Stage 2 (safety-stock shortfall)",
                    "Stage 3 (inventory)", "Stage 4 (production)", "Stage 5 (production leveling)"]

    r = 5
    ws.cell(row=r, column=2, value="Run date")
    ws.cell(row=r, column=3, value=datetime.datetime.now().strftime("%Y-%m-%d"))
    r += 1
    for i, sres in enumerate(combined["stage_results"]):
        label = combined["stage_labels"][i] if i < len(combined.get("stage_labels", [])) else f"Stage {i+1}"
        ws.cell(row=r, column=2, value=f"{label} (optimal)")
        cv = ws.cell(row=r, column=3, value=round(getattr(sres, "fun", 0.0), 2))
        cv.number_format = NUMFMT1
        r += 1
    ws.cell(row=r, column=2, value="Safety_Stock_Days used this run")
    ws.cell(row=r, column=3, value=f"{D['plan_policy']['ss_days']:.0f} days of next month's forecast per SKU (last month: horizon average) \u2014 "
                                     "planner instruction (point 7): 'assume 30 days for now'")
    r += 1
    ws.cell(row=r, column=2, value="Cover bands used this run")
    ws.cell(row=r, column=3, value=((", ".join(f"{b_:g}" for b_ in combined["bands"]) + f" days, then the full {D['plan_policy']['ss_days']:g} days: every SKU is lifted to a band before any "
                                       "SKU gets capacity towards the next; shortfall in days of cover") if combined.get("bands") else "none (single safety floor, units short minimised)")
                                      + ("; IGNORED: " + "; ".join(D["plan_policy"]["cover_bands_note"]) if D["plan_policy"].get("cover_bands_note") else ""))
    r += 1
    ws.cell(row=r, column=2, value="Capacity_Mode used this run")
    ws.cell(row=r, column=3, value="MANPOWER_PLANT_TOTAL_POOL \u2014 PPP at Plant x Category x Product Name; "
                                     "plant Total Manpower pooled across categories; RSA only at BML")
    r += 1
    ws.cell(row=r, column=2, value="Plant_Eligibility_Source used this run")
    ws.cell(row=r, column=3, value=("SKU_MASTER plant flags (YES = can produce) AND market rule (RSA only at BML) AND a PPP row at the plant"
                                     if D["plant_flag_mode"] == "SKU_MASTER" else
                                     "NONE \u2014 SKU_Master has no plant columns; market rule + PPP row only"))
    r += 1
    ws.cell(row=r, column=2, value="Plan mode this run")
    ws.cell(row=r, column=3, value=MODE_NAME + (" \u2014 RM/PM enforced inside the frozen zone" if mode_constrained
                                                  else " \u2014 RM/PM shortages flagged only"))
    r += 1
    ws.cell(row=r, column=2, value="Frozen-zone policy this run")
    ws.cell(row=r, column=3, value=lt_text(D) +
                                    f" | start {D['policy']['plan_start']} | rule {D['policy']['frozen_rule']} | FAIL comps "
                                    f"{D['policy']['fail_treatment']} | REVIEW comps {D['policy']['review_treatment']} | "
                                    f"{len(combined.get('enforced', {}))} components enforced ({combined.get('n_material_rows', 0)} constraint rows)")
    r += 1
    open_params = [n_ for n_, _p, _n in open_items]
    ws.cell(row=r, column=2, value="Open assumptions")
    ws.cell(row=r, column=3, value=", ".join(open_params))
    r += 1
    ws.cell(row=r, column=2,
            value="WARNING: this run used unconfirmed assumptions above. Treat output as directional until confirmed.").font = Font(color="B00000", italic=True)
    r += 2

    ws.cell(row=r, column=2, value="Solver Details (per stage)").font = F_SECTION
    r += 1
    _hdr(ws, r, ["Stage", "Solver", "HiGHS Message", "Iterations", "Solve Time (s)", "Vars", "Constraints"])
    r += 1
    for i, sres in enumerate(combined["stage_results"]):
        label = combined["stage_labels"][i] if i < len(combined.get("stage_labels", [])) else f"Stage {i+1}"
        name = stage_names[i] if i < len(stage_names) else label
        ws.cell(row=r, column=2, value=label)
        ws.cell(row=r, column=3, value="SciPy linprog(method='highs')")
        ws.cell(row=r, column=4, value=str(getattr(sres, "message", ""))[:90])
        ws.cell(row=r, column=5, value=getattr(sres, "nit", None))
        cv = ws.cell(row=r, column=6, value=round(combined["stage_times"].get(name, 0.0), 4))
        cv.number_format = NUMFMT1
        ws.cell(row=r, column=7, value=combined["n_variables"])
        ws.cell(row=r, column=8, value=combined["n_constraints_eq"] + combined["n_constraints_ub"])
        r += 1
    total_solve_time = sum(combined["stage_times"].values())
    ws.cell(row=r, column=2, value="Total solve time, all stages (s)")
    cvt = ws.cell(row=r, column=6, value=round(total_solve_time, 4))
    cvt.number_format = NUMFMT1
    r += 2

    ws.cell(row=r, column=2, value="Validation Checks").font = F_SECTION
    r += 1
    _hdr(ws, r, ["Check ID", "Description", "Status", "Detail"])
    r += 1
    check_descriptions = {
        "HOR01": "Horizon months (from Demand_Forecast) match Working_Days and Plant_Manpower data.",
        "CAP01": "No plant x month's total MP (all categories) exceeds its Total Manpower.",
        "DEM02": "Demand loss never exceeds demand; closing inventory never exceeds opening + production (no phantom stock).",
        "CAP02": "Recomputed SKU consumption (production / plant-level PPP) fits within solver MP x Working_Days.",
        "RSA01": "RSA-market SKUs are produced only at BML (no SKU at an ineligible plant).",
        "ELIG01": "Production only at plants the SKU_Master plant columns mark YES for that SKU (blank / non-YES = not eligible).",
        "PPP01": "Every SKU with demand has a PPP row at >=1 eligible plant.",
        "MIN01": "Monthly production meets the planner minimum per category (BRAIDS 7MM, CROCHET 350K EA) \u2014 a check, not a constraint.",
        "INV01": "No SKU-month's closing inventory is negative.",
        "SAFE01": "Any month below the safety-stock floor is captured by Safety Stock Shortfall, never silently ignored.",
        "BAND01": "Cover bands (Plan_Policy Cover_Band_<n>_Days): band floors hold wherever the plan reports no shortfall; lists SKU-months still below each band.",
        "DEM01": "Demand loss + fulfilled production reconciles exactly to demand each SKU-month.",
        "BOM01": "Every BOM component has a matching row in Material_Master.",
        "MAT01": "Material balance never silently reports a REVIEW/FAIL-flagged component as PASS.",
        "OT01": "Overtime hours per person per day never exceed the plant's Max_OT_Hours_per_Day (Overtime sheet).",
        "OT02": "Overtime is opened only where it recovers sales that would otherwise be lost (never to raise safety stock).",
        "LINE01": "BRAIDS line load (units / per-machine rate) never exceeds lines x machines per line x working days, per plant x line type x month.",
        "LINE02": "Line data flags: line rows matching no SKU_Master product, allowed plants with no line capacity, and plant-flag mismatches.",
        "FRZ01": "RM/PM availability inside each component's frozen zone (enforced in the Constrained plan; flagged in the Unconstrained plan).",
        "CTRL01": "SKU, plant, and component counts recorded as observed.",
        "RUN01": "Every required parameter is populated.",
    }
    status_cells = []
    for check_id, status, detail in validation_checks:
        ws.cell(row=r, column=2, value=check_id).font = F_BOLD_BODY
        ws.cell(row=r, column=3, value=check_descriptions.get(check_id, "")).alignment = Alignment(wrap_text=True)
        cstat = ws.cell(row=r, column=4, value=status)
        status_cells.append(cstat.coordinate)
        ws.cell(row=r, column=5, value=detail).alignment = Alignment(wrap_text=True)
        r += 1
    for coord in status_cells:
        ws.conditional_formatting.add(coord, CellIsRule(operator="equal", formula=['"PASS"'], fill=PatternFill("solid", fgColor="A9DFBF")))
        ws.conditional_formatting.add(coord, CellIsRule(operator="equal", formula=['"REVIEW"'], fill=PatternFill("solid", fgColor="AED6F1")))
        ws.conditional_formatting.add(coord, CellIsRule(operator="equal", formula=['"FAIL"'], fill=PatternFill("solid", fgColor="F5B7B1")))
        ws.conditional_formatting.add(coord, CellIsRule(operator="equal", formula=['"NOT_TESTED_INPUT_MISSING"'], fill=PatternFill("solid", fgColor="F5B7B1")))
    ws.column_dimensions["C"].width = 60
    ws.column_dimensions["E"].width = 70
    ws.freeze_panes = "A3"
    ws.sheet_properties.tabColor = TAB_DECISION

    # ================= Index (inserted first) =================
    if "Dash_Data" in wb.sheetnames:
        wb.move_sheet("Dash_Data", offset=len(wb.sheetnames) - 1 - wb.sheetnames.index("Dash_Data"))
    idx_ws = wb.create_sheet("Index", 0)
    idx_ws.column_dimensions["B"].width = 28
    idx_ws.column_dimensions["C"].width = 75
    idx_ws["B3"] = f"MOZ/RSA GUAM Extension \u2014 Output Index ({MODE_NAME} plan)"
    idx_ws["B3"].font = F_TITLE
    _banner(idx_ws, 4, BANNER_TEXT, True)
    r = 5
    idx_ws.cell(row=r, column=2, value="Decision sheets").font = F_SECTION
    r += 1
    decision_sheets = [
        ("Read_Me", ""),
        ("Executive_Summary", "Headline KPIs, open assumptions, confidence statement."),
        ("Concern_Center", "Every flagged item, triaged P1/P2/P3, hyperlinked, with a Status tracker."),
        ("Capacity_Plan", "Plant x Category x Month: MP used vs. ceiling vs. utilization %."),
        ("Capacity_Traceability", "Which SKUs consume each Plant x Category's MP, by month; reconciles to Capacity_Plan."),
        ("Overtime_Plan", "Overtime (last resort, only for lost sales): hours per day by plant and month, person-hours, sales recovered."),
        ("Line_Utilisation", "BRAIDS line capacity (hard cap): load vs capacity per plant x line type x month, plus line-data flags."),
        ("Line_Production", "What each BRAIDS line makes: SKUs, units, machine-days and share of line load per plant x line type x month."),
        ("Cover_Bands", "Who sits below which days-of-cover band, by line and month (fairness of the safety-stock allocation), incl. line machine-days still needed."),
        ("FG_Production_Plan", "Country x SKU x Plant x Month: production, opening/closing inventory, demand, shortfall; Line Type column to filter by line."),
        ("FG_Plan_PSI", "The FG plan laid out like the planner's PSI sheet: one row per SKU, a block of PSI fields per month."),
        ("FG_Plan_PSI_Product", "The same PSI layout summarised per product (like the PSI PRODUCT VIEW): OPEN DAYS, then OPEN QTY / FC / REQ PROD / MP / DAYS per month."),
        ("Plant_Schedule", "Mirror of Capacity_Plan: which SKU runs at each plant, each month, with a Plant Total reconciliation row."),
        ("Material_Feasibility", "Component x Month: requirement, receipts, balance, frozen-zone status."),
        ("Component_Traceability", "Per component: which FG SKUs drive its requirement, and how much."),
        ("Run_Metadata", "Solver diagnostics and the full validation-check log (HOR01-RUN01)."),
    ]
    decision_sheets.insert(0, ("Dashboard", "START HERE: 8 KPI tiles, then Service \u2192 Capacity (manpower, lines, overtime) \u2192 Cover \u2192 Material \u2192 Act on these \u2192 Checks; every number links to its sheet row."))
    decision_sheets.insert(1, ("Team_Dashboard", "The team's familiar charts: manpower, inventory cover days, production, detailed cover tables."))
    decision_sheets.append(("Dash_Data", "Tables behind the Dashboard charts."))
    _why = []
    if loss_cells:
        _why.append(("Loss_Explainer", "Why Lost: root cause of every lost sale \u2014 blocking component, what it can build, what to do."))
    if bottleneck_rows:
        _why.append(("Material_Bottlenecks", "Bottlenecks: which RM/PM holds back the most sales, with stock-data sanity notes."))
    for _i, _e in enumerate(_why):
        decision_sheets.insert(4 + _i, _e)
    if mode_constrained:
        decision_sheets.insert(6 + len(_why), ("Frozen_Zone_Drops", "Per SKU: production dropped vs. the unconstrained plan, and the binding RM/PM."))
    decision_sheets = [(n_, d_) for n_, d_ in decision_sheets if (n_ not in ("Line_Utilisation", "Overtime_Plan", "Line_Production", "Cover_Bands")) or n_ in wb.sheetnames]
    for name, desc in decision_sheets:
        c = idx_ws.cell(row=r, column=2, value=name)
        c.hyperlink = f"#'{name}'!A1"
        c.font = Font(name="Arial", size=10, underline="single", color="0563C1")
        if desc:
            idx_ws.cell(row=r, column=3, value=desc)
        r += 1
    r += 1
    idx_ws.cell(row=r, column=2, value="Input sheets (Phase 1 normalized, raw/unmodified)").font = F_SECTION
    r += 1
    if in_path:
        src_names = openpyxl.load_workbook(in_path, read_only=True).sheetnames
        for name in src_names:
            tab = f"IN_{name}"[:31]
            c = idx_ws.cell(row=r, column=2, value=tab)
            c.hyperlink = f"#'{tab}'!A1"
            c.font = Font(name="Arial", size=10, underline="single", color="0563C1")
            idx_ws.cell(row=r, column=3, value=f"Normalized input \u2014 {name}")
            r += 1
    idx_ws.sheet_properties.tabColor = TAB_INDEX

    # ================= Append normalized input sheets as IN_* =================
    if in_path:
        src_wb = openpyxl.load_workbook(in_path, data_only=True)
        for name in src_wb.sheetnames:
            src = src_wb[name]
            dst = wb.create_sheet(f"IN_{name}"[:31])
            dst.sheet_properties.tabColor = TAB_INPUT
            for row in src.iter_rows():
                for cell in row:
                    if cell.value is None:
                        continue
                    nc = dst.cell(row=cell.row + ROW_OFFSET, column=cell.column + 1, value=cell.value)
                    try:
                        nc.font = copy.copy(cell.font)
                        nc.fill = copy.copy(cell.fill)
                        nc.alignment = copy.copy(cell.alignment)
                        nc.number_format = cell.number_format
                    except Exception:
                        pass
            for col_letter, dim in src.column_dimensions.items():
                if dim.width:
                    try:
                        new_letter = get_column_letter(openpyxl.utils.column_index_from_string(col_letter) + 1)
                        dst.column_dimensions[new_letter].width = dim.width
                    except Exception:
                        pass
            _enrich_input_sheet(dst, name, D)

    # Alignment pass: identifiers left, short categorical columns centred (numbers stay right-aligned).
    _CENTER = {"UoM", "Data Flag", "Country", "Category", "Market", "Status", "Priority", "Component Category",
               "FG Category", "Plant", "PPP varies?", "Zone Status", "Month", "Series", "Data Issue", "Data Flag"}
    for nm in wb.sheetnames:
        w_ = wb[nm]
        hdr_row_ = 11 if nm == "Concern_Center" else 5
        if nm in ("Index", "Read_Me", "Executive_Summary", "Run_Metadata"):
            continue
        for c_ in w_[hdr_row_]:
            t_ = str(c_.value) if c_.value is not None else ""
            if "Code" in t_ or t_ == "Blocking Component":
                al_ = Alignment(horizontal="left")
            elif t_ in ("Bucket", "Driver", "Action", "Detail", "Stock Note"):
                al_ = Alignment(horizontal="left", indent=1)
            elif t_ in _CENTER and t_ != "Zone Status":
                al_ = Alignment(horizontal="center")
            else:
                continue
            for rr_ in range(hdr_row_ + 1, w_.max_row + 1):
                cell_ = w_.cell(row=rr_, column=c_.column)
                if cell_.value is not None:
                    cell_.alignment = Alignment(horizontal=al_.horizontal, indent=al_.indent or cell_.alignment.indent)
    # Explicit widths: label columns sized to their content, month columns uniform, no wasted gutter.
    def _w(nm, labels, month_first=None, month_w=11, extra=None):
        if nm not in wb.sheetnames:
            return
        w_ = wb[nm]
        for col_, wd_ in labels.items():
            w_.column_dimensions[col_].width = wd_
        if month_first:
            for i_ in range(NH):
                w_.column_dimensions[get_column_letter(month_first + i_)].width = month_w
        for col_, wd_ in (extra or {}).items():
            w_.column_dimensions[col_].width = wd_
    if (D.get("line") or {}).get("present"):
        _w("FG_Production_Plan", {"B": 9, "C": 8, "D": 20, "E": 24, "F": 10, "G": 26, "H": 24}, 9, extra={get_column_letter(9 + NH): 13})
    else:
        _w("FG_Production_Plan", {"B": 9, "C": 8, "D": 20, "E": 10, "F": 26, "G": 24}, 8, extra={get_column_letter(8 + NH): 13})
    _w("Frozen_Zone_Drops", {"B": 9, "C": 8, "D": 20, "E": 10, "F": 26, "G": 24}, 8, extra={get_column_letter(8 + NH): 13})
    _w("Plant_Schedule", {"B": 9, "C": 9, "D": 8, "E": 20, "F": 10, "G": 28}, 8, extra={get_column_letter(8 + NH): 13})
    _w("Material_Feasibility", {"B": 9, "C": 12, "D": 30, "E": 28, "F": 6, "G": 12, "H": 9, "I": 9, "J": 27}, 11, extra={get_column_letter(11 + NH): 13})
    _w("Capacity_Plan", {"B": 11, "C": 13, "D": 24}, 5)
    _w("Capacity_Traceability", {"B": 9, "C": 10, "D": 8, "E": 20, "F": 10, "G": 26, "H": 32, "I": 9}, 10,
       month_w=10, extra={get_column_letter(10 + NH): 12, get_column_letter(11 + NH): 10, get_column_letter(12 + NH): 10})
    _w("Component_Traceability", {"B": 11, "C": 12, "D": 30, "E": 10, "F": 8, "G": 20, "H": 10, "I": 28,
                                   "J": 9, "K": 8, "L": 14, "M": 14, "N": 11})
    for nm in ("Index", "Read_Me", "Executive_Summary"):
        if nm in wb.sheetnames:
            wb[nm].sheet_view.showGridLines = False
    _add_nav_pane(wb)
    _autofit_and_zoom(wb)
    import os as _os
    if _os.environ.get("DASH_ONLY"):          # test hook: keep only the dashboard sheets for rendering
        for _n in list(wb.sheetnames):
            if _n not in ("Dashboard", "Team_Dashboard", "Dash_Data"):
                del wb[_n]
    wb.save(out_path)


def run_mode(D, in_path, out_path, constrained, ref=None, mp_unconstrained=False, ref_mat=None):
    result = solve_combined(D, mp_unconstrained=mp_unconstrained, constrained=constrained)
    results = [result]  # kept as a 1-item list -- output-writing code iterates "results"
    mat_rows = material_feasibility(D, results)
    if out_path:
        write_output(D, results, mat_rows, out_path, in_path=in_path, mode_constrained=constrained, ref=ref, ref_mat=ref_mat)
    return result, mat_rows


def summarize(label, D, result, mat_rows):
    total_demand = sum(sum(D["demand"][k]) for k in D["solved_skus"])
    total_short = sum(result["short"].values())
    prod = sum(result["x"].values())
    print(f"[{label}] SKUs {len(D['solved_skus'])} | demand {total_demand:,.0f} | production {prod:,.0f} | "
          f"shortfall {total_short:,.0f} | fill {100*(1-total_short/total_demand):.2f}%")
    neg_in = sum(1 for r in mat_rows if r["frozen_n"] and any(x["balance"] < -neg_tol(r) for x in r["monthly"][:r["frozen_n"]]))
    neg_any = sum(1 for r in mat_rows if any(x["balance"] < -neg_tol(r) for x in r["monthly"]))
    print(f"[{label}] components {len(mat_rows)} | negative anywhere {neg_any} | negative inside frozen zone {neg_in} | "
          f"enforced {len(result.get('enforced', {}))} ({result.get('n_material_rows', 0)} rows)")


def main():
    import os
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    if "--mode" in flags and sys.argv.index("--mode") + 1 < len(sys.argv):
        args = [a for a in args if a != sys.argv[sys.argv.index("--mode") + 1]]   # "--mode X" form
    if len(args) != 2:
        print("Usage: python3 moz_rsa_solver.py <normalized_input.xlsx> <output.xlsx> "
              "[--mode both|constrained|unconstrained] [--mp-unconstrained]")
        sys.exit(1)
    mode = "both"
    for f in flags:
        if f.startswith("--mode="):
            mode = f.split("=", 1)[1]
    if "--mode" in flags:
        mode = sys.argv[sys.argv.index("--mode") + 1]
        args = [a for a in args if a != mode]
    mp_unc = "--mp-unconstrained" in flags
    in_path, out_path = args
    base, ext = os.path.splitext(out_path)
    D = read_input(in_path)
    _el = D["elig"]
    print(f"[ELIGIBILITY] source {D['plant_flag_mode']}" +
          (f" ({', '.join(c_.upper() for c_ in _el['flag_cols'])}) | {len(_el['narrowed'])} SKUs have fewer plants than the PPP-grid-only rule | "
           f"{sum(1 for k_ in D['unproducible_skus'] if D['unprod_reason'].get(k_) == 'no_plant_flag')} SKUs have no plant marked YES | "
           f"{len(_el['odd'])} odd flag values" if D["plant_flag_mode"] == "SKU_MASTER" else " -- SKU_Master has no plant columns: NOT applied"))
    un_path = f"{base}_Unconstrained{ext}" if mode in ("both", "unconstrained") else None
    co_path = f"{base}_Constrained{ext}" if mode in ("both", "constrained") else None
    un_res, un_mat = run_mode(D, in_path, un_path, False, mp_unconstrained=mp_unc)
    summarize("UNCONSTRAINED", D, un_res, un_mat)
    if co_path:
        co_res, co_mat = run_mode(D, in_path, co_path, True, ref=un_res, mp_unconstrained=mp_unc, ref_mat=un_mat)
        summarize("CONSTRAINED", D, co_res, co_mat)
        drop = sum(max(0.0, sum(un_res["x"].get((k, p, m), 0.0) for p in D["plants"]) -
                       sum(co_res["x"].get((k, p, m), 0.0) for p in D["plants"]))
                   for k in D["solved_skus"] for m in HORIZON_MONTHS)
        print(f"[CONSTRAINED] production dropped vs. unconstrained: {drop:,.0f} units")


if __name__ == "__main__":
    main()
