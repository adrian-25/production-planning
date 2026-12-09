#!/usr/bin/env python3
"""Make a SYNTHETIC December input from the November input (no December PSI is available).

usage: python -I scripts/make_synthetic_dec_input.py <nov_input.xlsx> <out_dec_input.xlsx>

What is real (carried from November, unchanged): SKU list, plant flags, BOM, PPP grid, manpower, lines, overtime, policies,
  demand for Dec-Mar, receipts for Dec-Mar, lead times, working days.
What is synthetic (derived, not from a PSI): opening FG for December = closing FG of the November CONSTRAINED plan;
  opening RM for December = closing balance after November in the same plan (floored at zero).
The horizon becomes Dec 2026 - Mar 2027 (4 months). Every changed fact is written into Read_Me and Run_Control (Confirmed = N).
The output must never be used for a real planning decision.
"""
import sys
import pathlib
import datetime
import openpyxl

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "solver"))
import moz_rsa_solver_lines as S          # noqa: E402  (vendored solver, unmodified; imported only to read the November closing state)


def header_map(ws, row=3):
    return {str(ws.cell(row, c).value).strip(): c for c in range(1, ws.max_column + 1) if ws.cell(row, c).value is not None}


def main(src, dst):
    D = S.read_input(src)
    result, mat = S.run_mode(D, src, None, True)           # constrained plan, no workbook written
    inv_nov = {k: result["inv"][(k, "Nov")] for k in D["solved_skus"]}
    rm_close = {r["component"]: r["monthly"][0]["balance"] for r in mat}

    wb = openpyxl.load_workbook(src)

    # --- Demand_Forecast: drop Nov, shift left ---
    ws = wb["Demand_Forecast"]
    assert ws.cell(3, 3).value == "Nov 2026", ws.cell(3, 3).value
    ws.delete_cols(3)

    # --- Opening_Inventory_FG: Dec opening = Nov closing of the constrained plan ---
    ws = wb["Opening_Inventory_FG"]
    ws.cell(3, 3).value = "Opening_Qty_Dec2026"
    n_fg = 0
    for r in range(4, ws.max_row + 1):
        sap, ctry = ws.cell(r, 1).value, ws.cell(r, 2).value
        if sap is None:
            continue
        k = (ctry, sap)
        if k in inv_nov:
            ws.cell(r, 3).value = round(inv_nov[k])
            ws.cell(r, 4).value = "SYNTHETIC (Nov Constrained plan closing FG)"
            n_fg += 1

    # --- Material_Master: Dec opening = Nov closing balance (>= 0); drop Receipts_Nov ---
    ws = wb["Material_Master"]
    hm = header_map(ws)
    c_open = next(c for h, c in hm.items() if h.startswith("Opening_Stock"))
    ws.cell(3, c_open).value = "Opening_Stock_Dec2026"
    n_rm = 0
    for r in range(4, ws.max_row + 1):
        comp = ws.cell(r, 1).value
        if comp is None:
            continue
        if comp in rm_close and isinstance(ws.cell(r, c_open).value, (int, float)):
            ws.cell(r, c_open).value = round(max(0.0, rm_close[comp]), 3)
            n_rm += 1
    ws.delete_cols(hm["Receipts_Nov"])

    # --- Material_Policy: plan start 1 Dec ---
    ws = wb["Material_Policy"]
    for r in range(4, ws.max_row + 1):
        if ws.cell(r, 1).value == "Plan_Start_Date":
            ws.cell(r, 2).value = datetime.datetime(2026, 12, 1)

    # --- labels: Read_Me and Run_Control ---
    ws = wb["Read_Me"]
    for r in range(3, ws.max_row + 1):
        ws.cell(r, 1).value = None
    lines = [
        "*** SYNTHETIC DECEMBER INPUT -- FOR TESTING THE PLANNING ASSISTANT ONLY. NOT A PSI BUILD. DO NOT USE FOR A PLANNING DECISION. ***",
        f"Generated: {datetime.datetime.now():%Y-%m-%d %H:%M} by scripts/make_synthetic_dec_input.py from the November 2026 input.",
        "Horizon: Dec 2026 - Mar 2027 (4 months). Carried unchanged from November: SKUs, plant flags, BOM, PPP, manpower, lines, overtime, policies, Dec-Mar demand and receipts.",
        f"Synthetic: Opening FG ({n_fg} rows) = closing FG of the November CONSTRAINED plan. Opening RM ({n_rm} components) = balance after November, floored at 0.",
        "Input_Checks is the November list, not re-classified for December.",
    ]
    for i, t in enumerate(lines):
        ws.cell(3 + i, 1, t)
    ws = wb["Run_Control"]
    rows = {ws.cell(r, 1).value: r for r in range(4, ws.max_row + 1) if ws.cell(r, 1).value}
    def rc(p, v, conf, note):
        r = rows.get(p) or ws.max_row + 1
        ws.cell(r, 1, p); ws.cell(r, 2, v); ws.cell(r, 3, "text"); ws.cell(r, 4, conf); ws.cell(r, 5, note)
        rows[p] = r
    rc("Input_Origin", "SYNTHETIC_FROM_NOV26", "N", "No December PSI exists. Built from November data for testing; see Read_Me. Replace with a real PSI build before any real run.")
    rc("Horizon_Months", "Dec 2026 - Mar 2027 (4 months)", "N", "Synthetic: November demand columns Dec-Mar, Nov column dropped")
    rc("Opening_FG_Source", "SYNTHETIC: Nov Constrained plan closing FG", "N", "Not a PSI OPEN QTY")
    rc("RM_Opening_Stock_Source", "SYNTHETIC: Nov Constrained plan closing balance (>= 0)", "N", "Not RM AVAILABILITY")
    wb.save(dst)
    print(f"saved {dst}: opening FG rows {n_fg}, opening RM rows {n_rm}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
