# Phase 0 recon: MOZ/RSA Planning Assistant (3 Dec 2026)

Environment: Windows, Python 3.13.3 venv (`.venv`), scipy 1.18.1, openpyxl 3.1.5, numpy 2.5.5. Solver run as `python -I moz_rsa_solver_lines.py`.
Originals in `Downloads\MOZ_RSA_WPP_All_Project_Files` untouched; working copies in `baseline/`.

## 1. Data flow (one page)
```
input.xlsx (18 sheets, header row 3, data from row 4, columns found by header name, data_only=True)
  -> read_input()  [solver:272]  horizon = month headers of Demand_Forecast (set_horizon, module globals)
       SKU_Master + Plant_PPP + Plant_Manpower + plant flags  -> allowed[sku,plant]  (flag YES AND market rule AND PPP row AND no data gap)
       Demand_Forecast, Opening_Inventory_FG, BOM (To_Not_Constrain marker drops a line), Material_Master (FAIL = no stock/factor)
       Plan_Policy (safety days, 1.3x ceiling, add-MP ramp, Cover_Band_n_Days), Overtime, Line_Types/Line_Capacity, Material_Policy
  -> solve_combined() [solver:660]  one HiGHS LP, lexicographic stages, each stage locks its optimum (+tol) as a constraint:
       1 lost sales -> (timing tie-break) -> 1b overtime hours -> 2.1..2.n cover bands (days short) -> 2 safety shortfall (units)
       -> 3 peak add-MP -> 4 total add-MP -> 5 add-MP churn -> 6 FG inventory -> 7 total MP -> 8 MP churn
       Constrained mode adds RM/PM rows inside each component's lead time (frozen zone).
  -> material_feasibility(), analyze_losses(), run_validation_checks()  [1183 / 1309 / 1450]
  -> write_output() [2074]  ~3,400 lines of openpyxl formatting; 25+ sheets; IN_* pass-through of the input
```
Timing (this machine): LP stages 6.6 s (Unconstrained); the full two-mode run takes 4 min 42 s, almost all in `write_output`. The "about 80 s" in the instructions does not hold here.
Solver keeps state in module globals (`set_horizon`, `_DATAGAP`, `_UNPROD`): always run it in a fresh subprocess.

## 2. Reference reproduction
The attached `Dec MOZ_RSA_WPP_Input_v0_16_Nov26_Bands8.xlsx` is NOT the November input (see section 3), so it cannot reproduce November.
I rebuilt the November input from the `IN_*` sheets of the reference outputs (`scratch/reconstruct_nov_input.py`; the Unconstrained and Constrained copies are identical) and ran the solver unmodified:

| | Reference | Reproduced |
|---|---|---|
| SKUs / demand | 404 / 40,722,648 | 404 / 40,722,648 |
| Unconstrained | 96.63 %, shortfall 1,374,132 | 96.63 %, 1,374,132 |
| Constrained | 95.90 %, shortfall 1,667,981 | 95.90 %, 1,667,981 |
| Cell-by-cell, all sheets, both workbooks | | identical except `Run_Metadata` run date and per-stage timings (19 cells) |

Caveat: the reconstructed input is built from the reference outputs, not from the original v0_16 file (which I do not have). A match is strong evidence but not proof the original file was identical.

## 3. What the attached "Dec" input really is
A hand-edited hybrid, not a builder output (builder would label `Opening_Stock_Dec2026`, update Read_Me):
- Horizon Dec 2026 - Mar 2027 (4 months), new demand, new opening FG (771 rows vs 398), new material stock/receipts, 412 SKUs (8 new), changed BOM lines.
- Read_Me still says "Nov 2026 run"; `Opening_Qty_Nov2026` / `Opening_Stock_Nov2026` headers kept although the values differ from November. Unclear which month they represent.
- **`SKU_Master!F4` contains a backtick** (LINDA COL 1, 40046524, MOZ). The solver crashes in `write_output` (line 2111, str minus float). I did not edit the original; a scratch copy with the cell blanked runs.
- **BOM `FG_Material` is stored as text in all 5,768 rows.** The solver matches BOM by integer SAP code, so 0 of 412 SKUs get a BOM. Material feasibility silently becomes empty (negative components: 0, versus 54 in November). `BOM01` still says PASS because it only checks component master data. Probe run: 99.71 % fill, 87,096 short, `BOM01` PASS: a clean-looking answer to the wrong question.
- Stray column G in `Demand_Forecast`: header is the date 2027-04-01, 466 cells hold `=F4`. Ignored by the solver (header regex stops there).
- `Material_Master` has a `Receipts_Apr` column and no `Receipts_Nov`; fine for Dec-Mar.
- Still valid: `Plant_PPP` has PPP_Nov..Mar, `Overtime` has OT_Max_Nov..Mar, `Plan_Start_Date` = 2026-12-01, 8 `Cover_Band_*` rows present.

## 4. Stale or inconsistent items
Solver (`moz_rsa_solver_lines.py`)
1. Docstring describes Sep-Mar, `moz_rsa_solver.py`, v1.3, "6-stage" objective, "SAFETY_STOCK_MONTHS = 0.5"; the code has 8+ stages and 1.0 month. Usage text names `moz_rsa_solver.py`. Default `HORIZON_*` (line 46) is Sep-Mar (overridden by `set_horizon`, harmless).
2. Section header at line 649 says "5-STAGE".
3. `BOM01` and nothing else detects a BOM key type mismatch (section 3). A new validation check is needed, outside the solver (our `validate_input`).
4. Module globals as state (4 `globals()[...]` writes).
5. `Dashboard_old` sheet is created and deleted inside `write_output`.
6. `claude/` folder holds an older solver copy (4,525 lines, v1.4) and the v1_3 instructions: duplicates to retire.

Builder (`build_moz_rsa_input.py`), never run since v1.3
7. **Drops the BOM `To_Not_Constrain` column** (writes 7 columns only). The Dec input has 3,542 'x' markers on 198 components; a builder run would silently re-constrain them. Must be fixed or worked around before the first real Dec build.
8. Fallback BOM rows keep whatever type the previous input had (text FG codes would stay text).
9. `psi_path.split("/")` leaves the full path in Read_Me on Windows; cosmetic.
10. Overwrites the planner's `Plan_Start_Date` note text.

Instructions v1.4
11. Says "yellow cells are planner-editable". In the input only Material_Master!E (lead time), Plant_Manpower!F, Material_Policy!B, Plan_Policy!B, Line_Types, Line_Capacity and Overtime are yellow. Demand, receipts, opening stock, PPP, SKU plant flags, manpower totals and production minimums are not. The brief's what-ifs need those. Needs an explicit editable-cell allowlist.
12. Run time "about 80 s" (section 3 of instructions): 4 min 42 s here.
13. Section 16 says the current input is `v0_16_Nov26_Bands8`; the file supplied under that name is the Dec hybrid.

## 5. Design consequences for Phase 1
- `validate_input` must check types (BOM FG code vs SKU code), stray characters in numeric columns, formulas in solver-read ranges, month consistency, receipts/PPP/OT columns for every horizon month, band values.
- `apply_changes` via openpyxl keeps formulas but drops their cached values; the solver reads `data_only=True`. Refuse edits when the workbook has formulas inside solver-read ranges, or recalc.
- Always run the solver as a subprocess; consider a summary-only path (LP without `write_output`) for what-if previews.
