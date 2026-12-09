#!/usr/bin/env python3
"""
build_moz_rsa_input.py -- month-on-month input builder for the MOZ/RSA WPP solver.

Reads the planner's PSI workbook (.xlsb) and LAST MONTH'S INPUT workbook (.xlsx, same layout as this
script writes) and writes the new input workbook for moz_rsa_solver.py.

  python3 build_moz_rsa_input.py <PSI.xlsb> <previous_input.xlsx> <new_input.xlsx>
          [--first-month Oct] [--fy-start-year 2026]

What comes from the PSI (re-read every month)
  SKU master, demand (FC RSA / FC MOZ), opening FG (PSI OPEN QTY of the first horizon month),
  RM/PM opening stock (RM AVAILABILITY closing of the month BEFORE the first horizon month) and receipts,
  conversion factors, BOM (PSI BOM sheet is primary), working days (INPUTS), plant-line evidence (CAPACITY).
What is carried from the previous input (planner-owned; edit the new file, then re-run the solver)
  Plant_PPP (must contain a PPP_<Mon> column for every horizon month), Plant_Manpower, Production_Minimums,
  Plan_Policy, Material_Policy, Plant_Capacity (superseded), per-code Lead_Time_Days, fallback BOM for FGs the
  PSI BOM sheet does not cover, and the SKU list used to flag NEW SKUs.
Horizon = first month with forecast .. Mar (the fiscal year ends in March). Override with --first-month.
Nothing is guessed: a SKU/product with no PPP, no BOM or no SKU row is flagged in Input_Checks (-> Concern_Center).
"""
import sys, re, copy, datetime, collections
import openpyxl
from openpyxl.styles import Font, PatternFill
from pyxlsb import open_workbook

MONTHS = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"]
PSI_BLOCK_W = 12          # PSI: month blocks of 12 columns (OPEN QTY, FC, PPP, ...) starting at column F
YEL = PatternFill("solid", fgColor="FFF2CC")


def k(x):
    try: return int(float(x))
    except Exception: return x


def num(v, default=0.0):
    return v if isinstance(v, (int, float)) else default


def load_psi(path):
    with open_workbook(path) as wb:
        out = {}
        for n in wb.sheets:
            with wb.get_sheet(n) as s:
                out[n] = [[c.v for c in r][:200] for r in s.rows()]
    return out


def hdr_style(src, dst):
    dst.font = copy.copy(src.font); dst.fill = copy.copy(src.fill); dst.alignment = copy.copy(src.alignment)


def clear(ws, from_row=4):
    ws.delete_rows(from_row, max(ws.max_row - from_row + 1, 1))


def write_rows(ws, rows, start=4, fills=None):
    for i, row in enumerate(rows):
        for j, v in enumerate(row, 1):
            c = ws.cell(row=start + i, column=j, value=v)
            if fills and j in fills: c.fill = fills[j]


def header_map(ws, row=3):
    return {str(ws.cell(row=row, column=c).value).strip(): c for c in range(1, ws.max_column + 1) if ws.cell(row=row, column=c).value is not None}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opt = {}
    for i, a in enumerate(sys.argv[1:]):
        if a.startswith("--") and i + 2 <= len(sys.argv[1:]):
            opt[a[2:]] = sys.argv[1:][i + 1]
    if len(args) < 3:
        print(__doc__); sys.exit(1)
    args = [a for a in args if a not in opt.values()]
    psi_path, prev_path, out_path = args[:3]
    d = load_psi(psi_path)
    prev = openpyxl.load_workbook(prev_path, data_only=True)
    wb = openpyxl.load_workbook(prev_path)             # template: keeps styles / notes / schema

    # ---------- horizon ----------
    fc = {}; fcdesc = {}
    for c, n in (("RSA", "FC RSA"), ("MOZ", "FC MOZ")):
        for r in d[n][2:]:
            if r[0] is not None:
                fc[(c, k(r[0]))] = [num(r[2 + i]) for i in range(12)]
                fcdesc[(c, k(r[0]))] = r[1]
    month_tot = [sum(v[i] for v in fc.values()) for i in range(12)]
    if "first-month" in opt:
        i0 = MONTHS.index(opt["first-month"][:3].title())
    else:
        i0 = next(i for i in range(12) if month_tot[i] > 0)
    if i0 == 0: sys.exit("Horizon cannot start in April (no prior-month closing stock in RM AVAILABILITY).")
    HM = MONTHS[i0:]; NH = len(HM); MI = list(range(i0, 12))
    if "fy-start-year" in opt:
        fy = int(opt["fy-start-year"])
    else:
        fy = None
        for c in range(3, prev["Demand_Forecast"].max_column + 1):
            m_ = re.match(r"^([A-Za-z]{3}) (\d{4})$", str(prev["Demand_Forecast"].cell(row=3, column=c).value or ""))
            if m_:
                mon, yr = m_.group(1), int(m_.group(2)); fy = yr if MONTHS.index(mon) <= 8 else yr - 1; break
        if fy is None: sys.exit("Cannot infer the fiscal-year start year; pass --fy-start-year 2026")
    YR = {m: (fy if MONTHS.index(m) <= 8 else fy + 1) for m in HM}
    first = HM[0]; first_y = YR[first]
    print(f"Horizon: {first} {first_y} - {HM[-1]} {YR[HM[-1]]} ({NH} months); opening FG = PSI '{first.upper()}' block; opening RM = {MONTHS[i0-1]} closing")

    # ---------- PSI SKU master / opening ----------
    P = [r for r in d["PSI"][3:] if r[2] is not None]
    hdr = d["PSI"][2]
    open_col = [i for i, h in enumerate(hdr) if h == "OPEN QTY"]
    OPEN_COL = open_col[i0]
    assert hdr[OPEN_COL + 1] == f"{first.upper()} FC", f"PSI block layout changed: expected '{first.upper()} FC' after OPEN QTY, found {hdr[OPEN_COL + 1]!r}"
    PPP_COL = OPEN_COL + 2
    sku = {}; opening = {}
    for r in P:
        key = (r[0], k(r[2]))
        sku[key] = dict(cat=r[1], item=r[3], prod=r[4], ppp=r[PPP_COL] if num(r[PPP_COL]) > 0 else None)
        opening[key] = num(r[OPEN_COL])
    demand = {key: [v[i] for i in MI] for key, v in fc.items()}
    matched = set(demand) & set(sku); unmatched = set(demand) - set(sku)
    psi_codes = {s for (_, s) in sku}
    prev_sku = {r[0] for r in prev["SKU_Master"].iter_rows(min_row=4, values_only=True) if r[0] is not None}

    # ---------- BOM: PSI sheet primary, previous input fallback ----------
    carried = [tuple(r[:7]) for r in prev["BOM"].iter_rows(min_row=4, values_only=True) if r[0] is not None]
    psi_bom = {}; dup_lines = []
    for r in d["BOM"][3:]:
        if r[0] is None or r[8] is None: continue
        key_ = (k(r[0]), k(r[8])); row_ = (k(r[0]), r[2], k(r[8]), r[9], num(r[10]), r[11], num(r[12]))
        if key_ in psi_bom: dup_lines.append((key_, psi_bom[key_], row_, r[1]))
        psi_bom[key_] = row_
    psi_bom_fgs = {a[0] for a in psi_bom}
    fallback = [r for r in carried if k(r[0]) not in psi_bom_fgs]
    bom = list(psi_bom.values()) + fallback
    bom_fgs = {k(r[0]) for r in bom}
    fb_fgs = sorted({k(r[0]) for r in fallback} & psi_codes)
    no_bom = sorted(psi_codes - bom_fgs)

    # ---------- Material master ----------
    conv = {}
    for r in d["Conversion Factor"][2:]:
        if r[0] is None: continue
        conv[k(r[0])] = dict(desc=r[1], uom=r[2], factor=num(r[4], 1.0))
    CLOSE_PREV = 2 + (i0 - 1) * 3 + 2
    rm = {}
    for r in d["RM AVAILABILITY"][3:]:
        if r[0] is None: continue
        rm[k(r[0])] = dict(desc=r[1], open=(r[CLOSE_PREV] if isinstance(r[CLOSE_PREV], (int, float)) else None), rec=[num(r[2 + i * 3]) for i in MI])
    pm = prev["Material_Master"]; hm_ = header_map(pm); prev_lt = {}
    for r in pm.iter_rows(min_row=4, values_only=True):
        if r[0] is not None: prev_lt[k(r[0])] = r[hm_["Lead_Time_Days"] - 1]
    bom_comps = {k(r[2]) for r in bom if r[2] is not None}
    comps = sorted(bom_comps, key=str)      # only components some BOM line uses matter for planning
    no_master = bom_comps - set(conv) - set(rm)
    fg_c = collections.defaultdict(set)
    for (c, s) in sku: fg_c[s].add(c)
    cc = collections.defaultdict(set)
    for r in bom:
        if r[2] is not None: cc[k(r[2])] |= fg_c.get(k(r[0]), {"UNKNOWN"})
    rsa_only = {c for c, s in cc.items() if s == {"RSA"}}

    def lead_default(c):
        s = str(c)
        return (120 if s[0] == "1" else 45 if s[0] == "2" else None) if s.isdigit() else None

    # ---------- PPP grid carried from previous input ----------
    wp = prev["Plant_PPP"]; hp = header_map(wp)
    missing = [m for m in HM if f"PPP_{m}" not in hp]
    if missing: sys.exit(f"Previous input's Plant_PPP has no column for {missing}. Add PPP_<Mon> columns for the new months first.")
    ppp_rows = []
    for r in wp.iter_rows(min_row=4, values_only=True):
        if r[0] is None: continue
        ppp_rows.append([r[0], r[1], r[2]] + [r[hp[f"PPP_{m}"] - 1] for m in HM] +
                        [r[hp["BOM_PPP"] - 1] if "BOM_PPP" in hp else None, r[hp["AVG_L3M_PPP"] - 1] if "AVG_L3M_PPP" in hp else None])
    ppp_keys = {(r[1], str(r[2]).strip().upper()) for r in ppp_rows}

    # ---------- working days ----------
    wd = {}; wd_note = []
    for i, r in enumerate(d["INPUTS"][2:]):
        if r[0] and isinstance(r[1], (int, float)):
            mon = str(r[0])[:3].title(); wd[mon] = r[1]
            for x in r[2:4]:
                if isinstance(x, str) and "educt" in x: wd_note.append((mon, r[1], x))
    missing_wd = [m for m in HM if m not in wd]
    if missing_wd: sys.exit(f"INPUTS sheet has no working days for {missing_wd}")

    # ---------- Read_Me ----------
    ws = wb["Read_Me"]
    for r in range(3, ws.max_row + 1): ws.cell(row=r, column=1).value = None
    lines = [
        "", f"Generated: {datetime.datetime.now():%Y-%m-%d %H:%M}",
        f"Source: {psi_path.split('/')[-1]} (PSI) + planner inputs carried from {prev_path.split('/')[-1]}.", "",
        f"Horizon: {first} {first_y} - {HM[-1]} {YR[HM[-1]]} ({NH} months, monthly grain). Months before {first} are elapsed (blank in FC RSA / FC MOZ).",
        "The solver reads the horizon from the Demand_Forecast month headers, so each month only the month columns change.",
        "Scope: RSA + MOZ sales markets, BRAIDS/CROCHET/WEAVES; plants BML, Nampula, Beira.",
        "Capacity: plant manpower (fixed totals) x PPP x working days; additional manpower is sized only after pre-build (see Plan_Policy).", "",
        f"SKUs (PSI): {len(sku)} | demand rows {len(demand)}: {len(matched)} matched to PSI, {len(unmatched)} excluded (classified in Input_Checks).",
        f"BOM lines: {len(bom)} = {len(psi_bom)} from the PSI BOM sheet (primary) + {len(fallback)} carried for FGs the PSI sheet does not cover ({len(fb_fgs)} PSI SKU codes). PSI FGs with NO BOM: {len(no_bom)}.",
        f"Components (Material_Master): {len(comps)}", "",
        f"Opening FG = PSI {first.upper()} block OPEN QTY. Opening RM = RM AVAILABILITY {MONTHS[i0-1]} CLOSING. Receipts = RM AVAILABILITY RECEIVES {first}-{HM[-1]}.",
        "Working days = PSI INPUTS sheet (Months / Working Days table, columns A:B).",
        "Every unconfirmed assumption is in Run_Control with Confirmed=N. Data observations are in Input_Checks and surface in Concern_Center.",
        "Yellow cells are planner-editable: change the input and re-run; never edit solver outputs.",
        "", "Build log: carried from the previous input -- Plant_PPP, Plant_Manpower, Production_Minimums, Plan_Policy, Material_Policy, lead times.",
    ]
    for i, t in enumerate(lines): ws.cell(row=3 + i, column=1, value=t)

    # ---------- Run_Control ----------
    ws = wb["Run_Control"]
    rcr = {ws.cell(row=r, column=1).value: r for r in range(4, ws.max_row + 1) if ws.cell(row=r, column=1).value}
    def rc(p, v=None, conf=None, note=None):
        if p not in rcr:
            r = ws.max_row + 1; ws.cell(row=r, column=1, value=p); ws.cell(row=r, column=3, value="text"); rcr[p] = r
        r = rcr[p]
        if v is not None: ws.cell(row=r, column=2, value=v)
        if conf is not None: ws.cell(row=r, column=4, value=conf)
        if note is not None: ws.cell(row=r, column=5, value=note)
    rc("Source_File", psi_path.split("/")[-1], note="As uploaded")
    rc("Horizon_Months", f"{first} {first_y} - {HM[-1]} {YR[HM[-1]]} ({NH} months)", note=f"{first} onward populated in FC RSA/FC MOZ. Solver reads months from the Demand_Forecast headers")
    rc("Demand_Reconciliation_Mode", "EXCLUDED_UNMATCHED", "N", f"{len(unmatched)} of {len(demand)} demand rows have no PSI row and stay excluded (not fabricated a category/PPP/BOM). Classified in Input_Checks: non-hair FMCG / hair SKU without SAP code / code present for the OTHER market / zero demand. Reconfirm for the hair-extension rows")
    rc("BOM_Source", "PSI_BOM_SHEET_PRIMARY", "Y", "Planner decision: PSI BOM sheet is primary; the previous input's BOM is used only for FGs the PSI sheet does not cover (listed in Input_Checks). FGs with no BOM anywhere are flagged in Concern_Center")
    rc("RM_Opening_Stock_Source", f"RM AVAILABILITY ({MONTHS[i0-1]} closing balance)", "N", f"Opening RM for the {first} horizon start = RM AVAILABILITY's {MONTHS[i0-1]} CLOSING column (a stock-on-hand figure, not a computed roll-forward). Confirm the PSI cut date: receipts/consumption after the cut are not in it")
    rc("PPP_Source", "PLANT_PPP_GRID (carried from previous input)", note=f"PPP = units/person/day at Plant x Category x Product Name, month-specific {first}-{HM[-1]}. Identical across plants. Products not in the grid are flagged PPP_GAP in Input_Checks")
    rc("Plant_Total_Manpower", None, "Y", "Planner-confirmed: fixed totals carried from the previous input (Plant_Manpower). Additional MP is sized only for peaks that pre-build cannot cover. The PSI INPUTS month-wise table is NOT used")
    rc("Opening_FG_Source", f"PSI {first.upper()} block OPEN QTY", "N", "PSI month blocks are 12 columns wide. Opening taken as stated in the PSI; not reconciled to a physical count")
    rc("Working_Days_Source", "PSI INPUTS sheet (Months / Working Days)", "N", ", ".join(f"{m} {wd[m]:g}" for m in HM) + ". " + ("; ".join(f"{m}: '{t}'" for m, _, t in wd_note) + " noted in the sheet" if wd_note else "No deduction notes in the sheet"))
    rc("RSA_Opening_RM_Stock_Mode", "NO_ASSUMPTION", "Y", "Planner decision (Oct 2026): no placeholder stock. A component with no stock figure in RM AVAILABILITY (or no Conversion Factor row) is flagged FAIL and every SKU that uses it is NOT planned -- nothing is defaulted")
    rc("Missing_Master_Data_Policy", "DROP_PLAN", "Y", "Planner decision (Oct 2026): no data assumptions anywhere. If stock or conversion data is not available, the SKUs that use the component are not planned; they appear as unplanned demand and as P1 'Material Data Missing' in Concern_Center. Fill the data in the PSI to bring them into the plan")
    rc("Conversion_Factor_Treatment", None, None, "Conversion Factor is a real UoM bridge. A missing row is NOT defaulted to 1: the component is flagged FAIL and its SKUs are not planned")
    rc("Input_Checks", "Input_Checks sheet", "Y", "Observations the solver cannot see itself (excluded-demand classes, BOM provenance, plant-line evidence, PPP gaps). Each row appears in Concern_Center")
    rc("Plant_Eligibility_Evidence", "See Input_Checks (PLANT_ELIGIBILITY)", "N", "Eligibility = SKU_Master plant YES flags (carried forward by the builder, planner-owned) AND market rule (RSA only BML) AND a PPP row at the plant. PSI CAPACITY sheet lists lines by plant for braid products only - evidence, not applied")

    # ---------- data sheets ----------
    ws = wb["SKU_Master"]
    # Plant columns (BML / BEIRA / NAMPULA: YES = this SKU can be produced at that plant) are planner-owned, NOT in the PSI.
    # They are carried forward from the previous input by (Country, SAP code); a SKU not in the previous input gets blanks (= not eligible) and a P1 check.
    _pws = prev["SKU_Master"]; _ph = header_map(_pws)
    _plant_cols = [h for h in _ph if h.upper() in ("BML", "BEIRA", "NAMPULA")]
    _pflags = {}
    for _r in range(4, _pws.max_row + 1):
        if _pws.cell(row=_r, column=1).value is None: continue
        _pflags[(_pws.cell(row=_r, column=2).value, _pws.cell(row=_r, column=1).value)] = [_pws.cell(row=_r, column=_ph[h]).value for h in _plant_cols]
    _flag_hdr_src = [_pws.cell(row=3, column=_ph[h]) for h in _plant_cols]
    _flag_row2 = _pws.cell(row=2, column=_ph[_plant_cols[0]]).value if _plant_cols else None
    _new_no_flags = []
    clear(ws)
    _rows = []
    for (_cc, _ss), _vv in sorted(sku.items(), key=lambda kv: (kv[0][0], kv[1]["cat"] or "", str(kv[0][1]))):
        _row = [_ss, _cc, _vv["cat"], _vv["item"], _vv["prod"], _vv["ppp"], f"PSI ({first})" if _vv["ppp"] else "MISSING"]
        if _plant_cols:
            if (_cc, _ss) in _pflags: _row += _pflags[(_cc, _ss)]
            else:
                _row += [None] * len(_plant_cols); _new_no_flags.append((_cc, _ss, _vv))
        _rows.append(_row)
    write_rows(ws, _rows)
    for _i, _h in enumerate(_plant_cols):
        _c = ws.cell(row=3, column=8 + _i, value=_h); hdr_style(_flag_hdr_src[_i], _c)
    if _flag_row2: ws.cell(row=2, column=8, value=_flag_row2)
    ws = wb["Demand_Forecast"]; hs = ws.cell(row=3, column=3); clear(ws)
    for c in range(3, ws.max_column + 1): ws.cell(row=3, column=c).value = None
    for i, m in enumerate(HM):
        c = ws.cell(row=3, column=3 + i, value=f"{m} {YR[m]}"); hdr_style(hs, c)
    write_rows(ws, [[s, c] + v for (c, s), v in sorted(demand.items(), key=lambda kv: (kv[0][0], str(kv[0][1])))])
    ws = wb["Opening_Inventory_FG"]; clear(ws)
    ws.cell(row=3, column=3, value=f"Opening_Qty_{first}{first_y}")
    write_rows(ws, [[s, c, v, f"PSI ({first} block OPEN QTY)"] for (c, s), v in sorted(opening.items(), key=lambda kv: (kv[0][0], str(kv[0][1])))])
    ws = wb["BOM"]; clear(ws); write_rows(ws, [list(r) for r in bom])

    ws = wb["Material_Master"]; h0 = ws.cell(row=3, column=7); clear(ws)
    ws["A2"] = (str(ws["A2"].value or "").split(" Blank stock")[0] + " Blank stock / conversion / receipts on a FAIL row = data not available in the PSI (never assumed); SKUs using that component are not planned.").strip()
    for c in range(1, ws.max_column + 1): ws.cell(row=3, column=c).value = None
    heads = ["Component", "Description", "UoM", "Conversion_Factor", "Lead_Time_Days", f"Opening_Stock_{first}{first_y}"] + [f"Receipts_{m}" for m in HM] + ["Source_Data_Flag", "Flag_Reason"]
    for i, h in enumerate(heads, 1):
        c = ws.cell(row=3, column=i, value=h); hdr_style(h0, c)
    rows = []; flags = collections.Counter()
    for c in comps:
        cv = conv.get(c, {}); rr = rm.get(c, {})
        desc = rr.get("desc") or cv.get("desc") or f"Component {c}"
        gaps = []
        if c not in rm or rr.get("open") is None: gaps.append("no stock figure in RM AVAILABILITY")
        if c not in conv: gaps.append("no Conversion Factor row")
        lt = prev_lt[c] if c in prev_lt else lead_default(c)
        if gaps:
            # Nothing is assumed: stock / factor / receipts stay blank, the SKUs that use it are not planned.
            flags["FAIL"] += 1
            rows.append([c, desc, cv.get("uom", ""), cv.get("factor"), lt, None] + ([None] * NH) +
                        ["FAIL", "Data not available in the PSI: " + " and ".join(gaps) + ". Nothing is assumed; every SKU that uses this component is not planned."])
            continue
        op = rr["open"]; flag, reason = "OK", None
        if c in rsa_only: flag, reason = "REVIEW", "RSA-attributable component; uses RM AVAILABILITY's real figure (no country split in that sheet), not independently verifiable against RSA's own ledger"
        flags[flag] += 1
        rows.append([c, desc, cv.get("uom", ""), cv["factor"], lt, op] + rr["rec"] + [flag, reason])
    write_rows(ws, rows, fills={5: YEL})

    ws = wb["MP_Capacity"]; h0 = ws.cell(row=3, column=1)
    mc = prev["MP_Capacity"]; oh = [c.value for c in mc[3]]
    old_rows = [r for r in mc.iter_rows(min_row=4, values_only=True) if r[0]]
    clear(ws)
    for c in range(1, ws.max_column + 1): ws.cell(row=3, column=c).value = None
    for i, h in enumerate(["Country", "Category"] + [f"MP_Ceiling_{m}" for m in HM] + [f"Working_Days_{m}" for m in HM], 1):
        c = ws.cell(row=3, column=i, value=h); hdr_style(h0, c)
    write_rows(ws, [[r[0], r[1]] + [r[oh.index(f"MP_Ceiling_{m}")] if f"MP_Ceiling_{m}" in oh else None for m in HM] + [wd[m] for m in HM] for r in old_rows])

    ws = wb["Plant_PPP"]; h0 = ws.cell(row=3, column=1)
    ws["A2"] = ("Planner-provided (PPPData.xlsx grid, carried month on month). PPP = units produced per person per working day, at Plant x Category x Product Name, "
                f"month-specific. Only {first}-{HM[-1]} are carried. BOM_PPP / AVG_L3M_PPP are reference only -- the solver uses the PPP_<Mon> columns.")
    clear(ws)
    for c in range(1, ws.max_column + 1): ws.cell(row=3, column=c).value = None
    for i, h in enumerate(["Plant", "Category", "Product_Name"] + [f"PPP_{m}" for m in HM] + ["BOM_PPP", "AVG_L3M_PPP"], 1):
        c = ws.cell(row=3, column=i, value=h); hdr_style(h0, c)
    write_rows(ws, ppp_rows)

    ws = wb["Material_Policy"]
    for r in range(4, ws.max_row + 1):
        p = ws.cell(row=r, column=1).value
        if p == "FAIL_Component_Treatment":
            ws.cell(row=r, column=2, value="SKU_NOT_PLANNED")
            ws.cell(row=r, column=3, value="Components with no stock figure and/or no conversion factor (FAIL): nothing is assumed; every SKU that uses them is NOT planned (P1 in Concern_Center). Fixed rule -- not a switch.")
        if p == "REVIEW_Component_Treatment":
            ws.cell(row=r, column=3, value="Components flagged REVIEW (RSA-attributable stock: real figure, not verifiable against the RSA ledger). USE_STOCK = enforce with the stock shown; UNCONSTRAINED = do not enforce.")
        if p == "Plan_Start_Date":
            ws.cell(row=r, column=2, value=datetime.datetime(first_y, (MONTHS.index(first) + 3) % 12 + 1, 1))
            ws.cell(row=r, column=3, value="Day 0 of every component's lead time. Matches the horizon start and the prior-month-closing RM opening stock.")
        if p == "Frozen_Month_Rule":
            ws.cell(row=r, column=3, value="OVERLAP = a month is frozen if ANY part of it falls inside the zone (conservative; 45d -> first 2 horizon months, 120d -> first 4). CONTAINED = only months that end inside the zone (45d -> first month, 120d -> first 3).")

    # ---------- Input_Checks ----------
    if "Input_Checks" in wb.sheetnames: del wb["Input_Checks"]
    ic = wb.create_sheet("Input_Checks")
    ic["A2"] = ("Data observations from the ETL that the solver cannot see by itself. Every row is listed in Concern_Center (Bucket DATA / ASSUMPTION). "
                "Not an input to the optimisation. Priority: P1 must resolve, P2 review, P3 informational.")
    ic["A2"].font = Font(name="Arial", size=10, italic=True)
    hs = wb["Run_Control"]["A3"]
    for i, h in enumerate(["Check_Type", "Class", "Priority", "Market", "Code", "Description", "Magnitude", "Detail"], 1):
        c = ic.cell(row=3, column=i, value=h); hdr_style(hs, c)
    checks = []
    if not _plant_cols:
        checks.append(["PLANT_FLAG_MISSING", "NO_PLANT_COLUMNS_IN_PREVIOUS_INPUT", "P1", "", "", "SKU_Master", None,
                       "Previous input has no BML / BEIRA / NAMPULA columns, so none were carried: the solver falls back to market + PPP-row eligibility (ELIG01 NOT_TESTED). Add the planner's YES flags."])
    for (_c, _s, _v) in _new_no_flags:
        _tot = sum(demand.get((_c, _s), [0]))
        checks.append(["PLANT_FLAG_MISSING", "NEW_SKU_NO_PLANT_FLAG", "P1", _c, _s, f"{_v['cat']} / {_v['prod']}", _tot,
                       "SKU is new (not in the previous input) so it has no plant YES flags: it is NOT eligible at any plant and stays unplanned until the planner marks the plant(s) YES in SKU_Master."])
    FMCG = re.compile(r'inecto|\baer\b|aer[- ]?o|aero|power pocket|renew|tcb|\bap\b|\bdk\b|spray|a/pride|godrej|slobs|gel\b', re.I)
    HAIRW = re.compile(r'braid|havana|taupe|twist|curl|yaki|million|linda|abuja|quattro|selfie|passion|bohemian|dred|dread|kinky|toto|silky|zed|italiano|marley|naturi|bella|amor|lula|moja|rainha|chonga|vibration|jozi', re.I)
    for key, v in sorted(demand.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        if key in sku: continue
        tot = sum(v); desc = str(fcdesc[key] or "")
        if tot == 0: cls, pr, det = "ZERO_DEMAND", "P3", "No forecast in the horizon -- nothing to plan."
        elif isinstance(key[1], int) and key[1] in psi_codes:
            other = "RSA" if key[0] == "MOZ" else "MOZ"
            cls, pr, det = "HAIR_CODE_IN_OTHER_MARKET", "P1", f"Code exists in PSI for {other} but not for {key[0]}. Real hair-extension demand not planned -- add the {key[0]} PSI row or confirm."
        elif FMCG.search(desc) or (isinstance(key[1], int) and not HAIRW.search(desc)):
            cls, pr, det = "NON_HAIR_FMCG", "P3", "Not a hair-extension product: other Godrej FMCG line (hair colour / air care / sprays) on the same forecast sheet."
        else:
            cls, pr, det = "HAIR_NO_SAP_CODE", "P1", "Hair-extension description but no SAP code in the forecast and no PSI row. Real demand not planned -- needs a code in PSI."
        checks.append(["EXCLUDED_DEMAND", cls, pr, key[0], key[1], desc, tot, det])
    descs = {s: v["item"] for (_, s), v in sku.items()}
    for fg in fb_fgs:
        checks.append(["BOM_OLDER_SOURCE", "NOT_IN_PSI_BOM_SHEET", "P2", "", fg, descs.get(fg), None, "FG has no lines in the PSI BOM sheet; BOM taken from the older (previous input) source. Verify it is still current."])
    st4 = {}
    for r in d["BOM"][3:]:
        if r[0] is not None and r[8] is not None and r[4] == 4.0 and k(r[0]) in psi_codes: st4[k(r[0])] = st4.get(k(r[0]), 0) + 1
    for fg, n in sorted(st4.items()):
        checks.append(["BOM_STATUS_FLAG", "BOM_STATUS_4_IN_PSI_SHEET", "P3", "", fg, descs.get(fg), n, f"{n} BOM line(s) carry BOM status 4 in the PSI BOM sheet (others are 1). Used as given; confirm status 4 is a valid, released BOM."])
    for fg in no_bom:
        isnew = fg not in prev_sku
        checks.append(["NEW_SKU_BOM_UNAVAILABLE", "NEW_SKU" if isnew else "NO_BOM_ANYWHERE", "P1", "", fg, descs.get(fg), None,
                       ("New SKU (not in the previous input). " if isnew else "") + "No BOM in the PSI sheet or the older source. Material need not checked for this SKU."])
    for key_, first_, second_, alt_ in dup_lines:
        checks.append(["BOM_DUPLICATE_LINE", "SAME_FG_COMPONENT_TWICE", "P2", "", key_[0], f"{second_[1]} / comp {key_[1]} {second_[3]}", None,
                       f"PSI BOM sheet lists this component twice for the FG (qty {first_[4]:g} then {second_[4]:g}, AltBOM {alt_:g}). Only the last line (qty {second_[4]:g}) is used; the lines are not summed. Confirm which is right, or whether they should add."])
    cap = {}
    for r in d["CAPACITY"][2:]:
        if r[1] is None or r[0] is None: continue
        pl = [p for p, v in (("BML", r[5]), ("Beira", r[6]), ("Nampula", r[7])) if isinstance(v, (int, float)) and v > 0]
        for nm in str(r[1]).split("/"): cap[(r[0], nm.strip().upper())] = pl
    dem_prod = collections.defaultdict(float)
    for key in matched:
        v = sku[key]; dem_prod[(v["cat"], str(v["prod"]).strip().upper())] += sum(demand[key])
    for (cat, prod), plants in sorted(cap.items()):
        if (cat, prod) not in dem_prod and (cat, prod) not in ppp_keys: continue
        elig = [p for p in ("BML", "Nampula", "Beira") if (cat, prod) in ppp_keys]
        extra = [p for p in elig if p not in plants]
        tot = dem_prod.get((cat, prod), 0.0)
        if (cat, prod) not in ppp_keys and not plants:
            checks.append(["PLANT_ELIGIBILITY", "NO_PLANT_LINES_AND_NO_PPP", "P2", "", prod, f"{cat} / {prod}", tot, "CAPACITY sheet shows no lines at any plant and Plant_PPP has no row: not producible in this model."])
        elif extra:
            checks.append(["PLANT_ELIGIBILITY", "MODEL_ALLOWS_PLANTS_WITHOUT_LINES", "P2", "", prod, f"{cat} / {prod}", tot,
                           f"PSI CAPACITY sheet lists lines at: {', '.join(plants) or 'NO plant'}. Model allows (via Plant_PPP): {', '.join(elig)} (MOZ-market SKUs). Plants without lines: {', '.join(extra)}. Remove the Plant_PPP rows to restrict."])
    for m, days, t in wd_note:
        checks.append(["WORKING_DAYS_NOTE", f"{m.upper()}_{t.upper().replace(' ', '_')}", "P3", "", m, "Working days source: PSI INPUTS sheet", days, f"INPUTS carries the note '{t}' next to {m} ({days:g} working days). Confirm the calendar."])
    for (cat, prod) in sorted({(v["cat"], str(v["prod"]).strip().upper()) for v in sku.values()}):
        if (cat, prod) not in ppp_keys:
            psi_ppp = [r[6 + i0] for r in d["PPP"][2:] if r[2] and r[1] == cat and str(r[2]).strip().upper() == prod]
            checks.append(["PPP_GAP", "PRODUCT_NOT_IN_PPP_GRID", "P1", "", "", f"{cat} / {prod}", dem_prod.get((cat, prod), 0.0),
                           f"No row in the planner PPP grid, so these SKUs cannot be produced until a PPP row is added to Plant_PPP. PSI PPP sheet lists {psi_ppp[0] if psi_ppp else 'no value'} for {first} (not applied without planner confirmation)."])
    for i, row in enumerate(checks):
        for j, v in enumerate(row, 1): ic.cell(row=4 + i, column=j, value=v)
    for col, w in zip("ABCDEFGH", [26, 38, 9, 9, 14, 46, 14, 150]): ic.column_dimensions[col].width = w
    ic.freeze_panes = "A4"

    wb.save(out_path)
    cnt = collections.Counter((c[0], c[1]) for c in checks)
    print(f"Saved {out_path}")
    print(f"SKUs {len(sku)} | demand rows {len(demand)} ({len(matched)} matched, {len(unmatched)} excluded) | BOM lines {len(bom)} | components {len(comps)} {dict(flags)}")
    for kk, vv in sorted(cnt.items()): print("  check", kk, vv)


if __name__ == "__main__":
    main()
