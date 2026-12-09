# MOZ/RSA WPP — Project Instructions (v1.4, Nov 2026 run, solver v2.2)

**Governing principle:** Say what's assumed, out loud, before the numbers move. A clean answer to the wrong question is worse than a disclosed gap in the right one. Attribution is not recovery — test it.

Production-planning LP solver for the Darling Group hair-extension business (BRAIDS / CROCHET / WEAVES), two sales markets — **RSA** and **MOZ** — sharing capacity across three plants: **BML, Nampula, Beira**. It converts demand forecasts into an optimized finished-goods plan across SKUs, plants and months, with BOM explosion, a lead-time-aware RM/PM constraint, a safety-stock floor with **cover bands**, additional-manpower sizing, BRAIDS line capacity, last-resort overtime, and a planner-first drill-down (Dashboard → sheet → SKU). Planner contact: **Valter Dos Santos Rodrigues** (SA/MOZ planner). Owner of the project: Punyadeep (signs with first name only).

Tags: `[POLICY]` planner/business rule · `[MODEL]` model structure · `[SOLVER]` solve behaviour · `[OUTPUT]` workbook contract.

---
## WHAT CHANGED SINCE v1.3 (in order)

| Ver | Change |
|---|---|
| v1.3 … v1.6 | Unchanged from the v1.3 instructions: plant flags from SKU_Master, Nov 12 planner decisions (3 %/month ramp, 10 % additional-MP ceiling, MP 2,230 / 200 / 450, horizon Nov 26 – Mar 27), BRAIDS hard line cap (per machine), next-month safety floor + DOS row + filtered subtotal, overtime last resort. |
| **v1.7 Line views** | `Line_Production` sheet (what each BRAIDS line makes); `Line Type` column in `FG_Production_Plan`; `FG_Plan_PSI` (FG plan in the planner's PSI layout). |
| **v1.8 Cover bands + PSI product + 0 OUT** | `Plan_Policy` rows `Cover_Band_<n>_Days` (see §6). New `Cover_Bands` sheet, check `BAND01`. `FG_Plan_PSI` trimmed to the fields the solver fills; new `FG_Plan_PSI_Product` (PSI PRODUCT VIEW). 0 days of cover shown as black "0 OUT"; "no FC" when no forecast next month. |
| **v1.9 Loss colours + links** | Demand Loss cells coloured by cause and clickable: ORANGE RM/PM → Material_Bottlenecks / Material_Feasibility · PURPLE no capacity → Line_Utilisation / Capacity_Plan · ROSE data gap / other → Loss_Explainer. |
| **v2.0 – v2.1 Dashboard** | Dashboard rebuilt in lever order and slimmed (see §12). SKU-drops chart + clickable top-12 SKU list. Excel repair error from an overlapping merge fixed. |
| **v2.2 Finer bands** | Nov input v0_16: bands 2 / 4 / 6 / 8 / 10 / 15 / 20 / 25 days, then `Safety_Stock_Days` (30). ~80 s for both plans. |

Everything in v1.3 not mentioned stands (no data assumptions, scrap ÷ 100, PSI BOM primary, shared RM pool, two plans, etc.).

---
## 0. TWO PLANS, ONE INPUT [POLICY]
| Plan | What it is | RM/PM |
|---|---|---|
| **Unconstrained** | Meets demand + cover using stock, production, additional manpower, line capacity, overtime. | Checked after the fact against each component's lead time; shortages **flagged, never used to drop production**. |
| **Constrained** | Same plan **with RM/PM enforced inside each component's lead time.** | Cumulative requirement ≤ opening stock + cumulative receipts for every lead-time month. |
Constrained also gets `Loss_Explainer`, `Material_Bottlenecks`, `Frozen_Zone_Drops` and solver-tested "released if fixed" numbers.

## 1. WHAT THIS DELIBERATELY DOES NOT DO [POLICY]
- Does not re-optimize RM/PM procurement; mandatory banner on material views: **"Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY — NOT A RE-OPTIMIZED PROCUREMENT PLAN | PLAN MODE: …"**.
- No MOQ / `EXPEDITE_REQUIRED`. RSA/MOZ are sales markets, not production sites. One flat safety-stock rule for all SKUs.
- Never fabricates a forecast, PPP, BOM, stock, **line rate, overtime hours or cover band value**; gaps are left unplanned/flagged.
- Production minimum (BRAIDS 7M / CROCHET 350K per month) is a **check** (`MIN01`), not a constraint.
- Does not apply Constraints / Blackout / Sales-to-Deduct separately; does not read FC Worked; does not use the PSI INPUTS manpower table.
- On-ground changes go through the **input workbook and a re-run**, never by editing outputs.
- Does not model SKU priority/margin when stock is scarce. Duplicate BOM lines: last kept and flagged.
- **Line capacity applies to BRAIDS only.** Extra shifts / machine / PPP changes only via overtime hours.
- Does not optimise overtime vs hiring cost; **overtime is never opened for cover** (only for sales that would be lost).
- **Cover bands do not trade sales for cover**: lost sales are minimised first; a full line stays at its stock level (see §6, open item 1).

## 2. SCOPE, HORIZON, UOM [POLICY]
- Monthly grain; horizon = first month with forecast through March (**Nov 2026 – Mar 2027**). Months are read from the `Demand_Forecast` headers; every month-specific sheet must carry the same months. Never hard-code months.
- Opening FG = PSI OPEN QTY of the first month's block. Opening RM = `RM AVAILABILITY` closing of the month before the horizon (confirm PSI cut date).
- FG in EA; RM/PM native unit; `requirement = production × BOM qty × (1 + Scrap_Pct/100) ÷ conversion factor`.
- Demand rows with no SKU_Master row are excluded and classified in `Input_Checks`.
- Grain: FG = SKU × Month; capacity = Plant × Category × Month; lines = Plant × Line type × Month; material = Component × Month. RSA and MOZ share one RM pool.

## 3. RUN CHAIN [POLICY]
```
python3 build_moz_rsa_input.py <PSI.xlsb> <previous_input.xlsx> <new_input.xlsx> [--first-month Dec] [--fy-start-year 2026]
# review Input_Checks + Run_Control (Confirmed = N), edit yellow cells, then
python3 -I moz_rsa_solver_lines.py <new_input.xlsx> <name>.xlsx [--mode=both|constrained|unconstrained] [--mp-unconstrained]
```
Writes `<name>_Unconstrained.xlsx` and `<name>_Constrained.xlsx`. Runtime ≈ 80 s for both with 8 cover bands. The builder loads the previous input as a template, so `Line_Types`, `Line_Capacity`, `Overtime`, `Plan_Policy` (incl. `Cover_Band_*`) and their `Run_Control` rows should **carry forward untouched** — builder not re-executed since v1.3 (no PSI in the build session): **test on the first Dec run and check the `Cover_Band_*` rows arrive.**

**Monthly runbook:** 1 run builder with last month's input · 2 read `Input_Checks` and Concern Center items `Line Row Unmatched`, `Line Capacity Missing`, `Plant Flag Missing` · 3 planner-owned edits in the new input: `Plant_PPP`, `Plant_Manpower`, `Production_Minimums`, `Plan_Policy` (incl. cover bands), `Material_Policy`, `Line_Types`, `Line_Capacity`, `Overtime` (add `OT_Max_<Mon>` columns for the new horizon if wanted) · 4 run the solver, start at the Dashboard · 5 **regression rule:** with no `Line_Types` / `Line_Capacity` / `Overtime` / `Cover_Band_*` rows the solver reproduces the previous release exactly (checked at v1.4–v1.6 and again for the cover bands: v0_14 → 96.63 % / 95.90 %).

## 4. INPUT WORKBOOK — EVERYTHING EDITABLE LIVES HERE [POLICY]
Yellow cells are planner-editable; header row 3, data from row 4; columns located by header name.
| Sheet | Purpose |
|---|---|
| `Read_Me`, `Run_Control` | Provenance; every assumption with `Confirmed = Y/N` (incl. `Cover_Bands`). |
| `SKU_Master` | From PSI + planner plant flags BML / BEIRA / NAMPULA (YES = can produce). |
| `Demand_Forecast`, `Opening_Inventory_FG`, `BOM`, `Material_Master` | From PSI (FAIL = stock and/or conversion missing → SKUs not planned). |
| `Plant_PPP`, `Plant_Manpower`, `Production_Minimums`, `Material_Policy`, `MP_Capacity`, `Plant_Capacity` (superseded) | As before. |
| `Plan_Policy` | `Safety_Stock_Days` (30), `Inventory_Cap_x_SS` (1.3), `Additional_MP_Allowed`, `Add_MP_Max_Ramp_Up_Pct` / `_Down_Pct` (3), `Add_MP_Max_Total_Pct` (10), `OT_Extends_Line_Capacity` (YES/NO), **`Cover_Band_1_Days … Cover_Band_n_Days`** (Nov: 2, 4, 6, 8, 10, 15, 20, 25; each > 0 and < `Safety_Stock_Days`; blank = unused; none = single safety floor). |
| `Line_Types`, `Line_Capacity`, `Overtime` | As v1.4–v1.6. |

## 5. CAPACITY [MODEL]
### 5a. Manpower × PPP
```
Σ_sku Production[sku,p,m] / PPP[p,c,product,m]  ≤  (MP[p,c,m] + OT[p,c,m]) × WorkingDays[m]
Σ_c MP[p,c,m] ≤ Total_Manpower[p] + Add[p,m]
```
One pool across categories. Eligibility = SKU_Master flag YES AND market rule AND PPP row AND material data complete. Order: pre-build (closing FG up to `max(1.3 × floor, opening)`), then additional MP (3 %/month ramp, 10 % of base ceiling).
### 5b. BRAIDS line capacity (hard cap) [POLICY]/[MODEL]
Planner rates **per machine**. `Σ Production / (units per machine per hour × Hours_per_Day) ≤ Lines × Machines_per_Line × WorkingDays (+ overtime running time)`. BML uses the BML rate; Beira and Nampula both use the WML rate (assumption); `Hours_per_Day` 8.75 at all plants (assumption). "Allowed but no line capacity" stays allowed and is flagged loudly (`Line Capacity Missing`, `Line_Utilisation` flag table, Dashboard). Name map applied (AMOR→AMOR BRAID, CHONGA→CHONGA BRAID, NO FUSS→NO FUSS BRAID, YAKI BRAID OMBRE→OMBRE YAKI BRAID, RAINHA NEW→RAINHA BRAIDS (confirm), ABUJA→ABUJA PLUS unplanned).
### 5c. Overtime — last resort [POLICY]/[MODEL]
Hours per person per day on top of 8.75 h, max 4. Order of levers: base MP → pre-build → additional MP → overtime. **Opened only for sales that would otherwise be lost; never for safety stock or cover bands.** Stage 1b minimises overtime person-hours with lost sales locked. With `OT_Extends_Line_Capacity = YES` machines also run the extra hours. Overtime cannot recover material-limited sales. Assumptions to confirm: 8.75 h shift; additional MP can work overtime; uniform average hours per plant-category.

## 6. FG PRODUCTION MODEL [MODEL] / [SOLVER]
**Variables:** `x[sku,plant,m]`, `inv`, `short`, `safety_short`, **`band_short[band,sku,m]`**, `MP`, `Add`, `Peak`, churn terms, overtime `e`, line overtime `g`.
**Safety floor:** `SS[sku,m] = Safety_Stock_Days/30 × demand[m+1]` (last month: horizon-average demand). **Band floor:** `days/30 × demand[m+1]`, same rule.
**Objective — lexicographic** (each stage locks within max(1 unit, 0.5 %); cover-band stages `tol_abs = 1e-3`):
1 lost sales (cell-pinned; timing tie-break) · 1b overtime person-hours (only when sales are recovered) · **2.1 … 2.n cover bands in ascending order: minimise total DAYS short** (1 unit short = 30 ÷ next-month demand days, so every SKU weighs the same; every SKU-month pinned before the next band) · 2 safety shortfall to the full `Safety_Stock_Days` (**units**) · 3 peak additional MP · 4 total additional MP-months · 5 additional-MP churn · 6 total FG inventory · 7 total MP · 8 MP churn.
**Behaviour to know:** (a) inside a band, small-demand SKUs gain more days per unit and are covered before large ones; (b) the final 25 → 30 day stage minimises units short with **no SKU-order rule** (open: biggest-SKU-first); (c) a SKU on a line that is 100 % full with sales stays at its level — sales rank above cover (Dec Yaki, 22 SKUs at 0 days).
Constrained plan only: RM/PM rows (§7).

## 7. RM/PM LEAD TIME ("FROZEN ZONE") [POLICY]
Per-component `Lead_Time_Days` from `Plan_Start_Date` (2026-10-01 carried; check for Nov/Dec). `OVERLAP` = frozen if any part inside; `CONTAINED` = only months ending inside. **Largest sensitivity, still to confirm.** Enforcement: OK enforced · REVIEW enforced with stock shown · FAIL not planned · blank lead time never enforced. Balance 0 inside the window = LIMITING.

## 8. BOM EXPLOSION & MATERIAL FEASIBILITY [MODEL]
PSI BOM sheet primary; duplicates keep last line; status-4 lines listed; no data assumed (FAIL components → SKUs unplanned, P1).

## 9. WHY SALES ARE LOST — BUCKETS [OUTPUT]
Buckets: **DATA** · **SUPPLY** (RM/PM shortage in lead time, no stock/receipt, broad shortage) · **ALLOCATION** (shared stock) · **CAPACITY** (line at cap, plant at cap, overtime) · TARGET · INVENTORY · ASSUMPTION · MODEL · OTHER. Root-cause order: hard material shortage → shared stock → line at cap (≥ 99 % incl. overtime) → plant at manpower cap → other. **Colour code everywhere a loss is shown: ORANGE = RM/PM (SUPPLY + ALLOCATION), PURPLE = capacity, ROSE = data / other.** Attribution ≠ recovery: Constrained runs solver tests (Released if Fixed Alone, all DATA fixed, all bottlenecks fixed).

## 10. DATA QUALITY GATE [POLICY]
`Input_Checks` types incl. `PLANT_FLAG_MISSING`, `PLANT_FLAG_WITHOUT_PPP`; line data flags raised by the solver from `Line_Capacity`. A REVIEW/FAIL component is never reported clean.

## 11. VALIDATION CHECKS [SOLVER]
PASS / REVIEW / FAIL / NOT_TESTED_INPUT_MISSING. `HOR01` · `CAP01` · `CAP02` · `INV01` · `SAFE01` · `DEM01/02` · `BOM01` · `MAT01` · `RSA01` · `ELIG01` · `PPP01` · `MIN01` (check) · `FRZ01` · `CTRL01` · `RUN01` · `LINE01` · `LINE02` · `OT01` · `OT02` · **`BAND01`** (REVIEW when the lowest band is not reached everywhere; FAIL if a band floor is violated while no shortfall is reported; NOT_TESTED with no bands).
Nov run: PPP01 FAIL (Abuja), MIN01 FAIL, BOM01 / LINE02 / BAND01 REVIEW, FRZ01 REVIEW (Unconstrained) — expected and disclosed.

## 12. OUTPUT WORKBOOK [OUTPUT]
**Order:** `Index` → `Dashboard` → `Team_Dashboard` → `Read_Me` → `Executive_Summary` → `Concern_Center` → `Loss_Explainer`* → `Material_Bottlenecks`* → `Capacity_Plan` → `Overtime_Plan` → `Line_Utilisation` → `Line_Production` → `Cover_Bands` → `Capacity_Traceability` → `Frozen_Zone_Drops`* → `FG_Production_Plan` → `FG_Plan_PSI` → `FG_Plan_PSI_Product` → `Plant_Schedule` → `Material_Feasibility` → `Component_Traceability` → `Run_Metadata` → `Dash_Data` → `IN_*` passthrough. (*Constrained / when losses exist.)
**Layout contract:** row 1 output-sheet nav, row 2 input-sheet nav, title row 3, banner row 4, header row 5, column A gutter; AutoFilter on every table; month labels `Nov-26`; fills blue = input, green = solver decision, grey = totals.
**Dashboard (v2.1, ~100 rows, 1 chart):** 8 KPI tiles (service, BRAIDS lines at cap, overtime, additional MP, SKUs at 0 days, RM/PM, data gaps, months below minimum) → A Service (units by month incl. lost by cause; **top-12 SKU drops chart + clickable list: SKU → Loss_Explainer row, peak month → FG plan row**) → B Capacity (B1 manpower % of base; B2 line utilisation on normal hours: red = hard cap incl. overtime, amber = running overtime; B3 overtime) → C Cover → D Material → E Act on these (top 8) → F Checks. Every number/row/→ links to its sheet row. Keep it sharp: do not add charts or sections without removing something. Dash_Data feeds the charts and Team_Dashboard.
**FG_Production_Plan:** Line Type column; DOS row: BLACK "0 OUT" stock-out · RED < ½ target · YELLOW below target · GREEN target to ceiling · BLUE above · "no FC" no forecast next month; Demand Loss cells coloured by cause + clickable; filtered subtotal in row 3.
**FG_Plan_PSI** (per SKU) and **FG_Plan_PSI_Product** (per Country × Category × Product, OPEN DAYS lead column, sorted by first-month MP): fields OPEN QTY, FC, (PPP SKU sheet only), REQ PROD, CLOSING, MP, DAYS, DEMAND LOSS (blue header = not a PSI field). MP = Σ production ÷ (PPP × working days). DAYS = closing ÷ next-month demand × 30. Row 3 = subtotal of filtered rows.
**Line_Production:** units, machine-days, share of line load per plant × line type × month, SKU rows. **Cover_Bands:** per scope (all SKUs, each line type, non-BRAIDS) × month: SKUs at 0 days, below each band / target, units short, machine-days still needed. **Line_Utilisation / Overtime_Plan / Concern_Center / Capacity_Traceability:** as v1.4–v1.6.

## 13. NOV 2026 REFERENCE RUN (input v0_16; 404 SKUs, demand 40,722,648)
| Step | Unconstrained fill | Constrained fill |
|---|---|---|
| v1.6 overtime (previous final) | 96.63 % (shortfall 1,374,132) | 95.90 % (1,667,981) |
| **v2.2 cover bands 2/4/…/25** | **96.63 %** (1,374,132) | **95.90 %** (1,667,981) |
- Cover bands change where stock sits, not lost sales. SKUs at 0 days Nov–Mar: Unconstrained 4/23/1/2/6, Constrained 20/42/15/9/7 (before bands: Yaki 10/23/10/18/6). Capacity for cover runs out between 15 and 20 days in Nov (Unconstrained: 28 SKUs below 20 d, 84 below 25 d, 231 below 30 d).
- Dec: Yaki line 100 % at all plants, overtime fully used to recover 570,559 lost units → 22 Yaki SKUs end Dec at 0 days (e.g. SUPER N. LOOK COL 39 / 40046545: Dec demand 196,934, nothing left for the 2-day floor of ~3,150 units). Constrained Nov: same SKU is also RM/PM-blocked (PP BOBBIN T-TYPE #39, 10010670, short ~8.7K).
- Remaining loss: unplanned SKUs (Abuja, data gaps) in Unconstrained; plus RM/PM in Constrained (277K).
- Checks: layout from cell values; LibreOffice recalculation of formulas; links resolved; **workbooks opened in Excel only by the user (a repair prompt on an earlier build was caused by an overlapping merged range, fixed)**.

## 14. DECISIONS RECORDED AND OPEN ITEMS
**Decided (Nov 2026):** hard line cap; per-machine rates; names matched to SKU_Master; line capacity BRAIDS only; Abuja known gap; discontinued products follow the forecast; "allowed but no line capacity" stays allowed with a loud flag; 30-day cover on next month's forecast; DOS row + colours; filtered subtotal; overtime only for lost sales, hours-based, max 4 h/day; **cover bands: every SKU reaches band n before any SKU goes towards band n+1; bands 2/4/6/8/10/15/20/25 then 30 (requested by Punyadeep 30 Nov — keep Confirmed = N in Run_Control until Valter signs off the values); 0 days shown as "0 OUT"; loss cells coloured by cause and linked; Dashboard slim.**
**Open — confirm with the planner:**
1. **Dec cover on the full Yaki line:** allow overtime for the lowest band only / trade a bounded amount of sales / accept 0 days.
2. **SKU order after the last band** (25 → 30 days): none today; option "biggest SKU first" (or most lost sales).
3. `OT_Extends_Line_Capacity` (do machines run overtime hours?); normal shift 8.75 h; WML rate for Beira + Nampula; Hours_per_Day at Beira / Nampula; can additional MP work overtime?
4. RAINHA NEW → RAINHA BRAIDS; AMOR at Nampula flag; MOJA at Beira (WML rate 0); Ultra Xpression / Bongo Curl / Zed Braid line rows.
5. Last-month floor uses horizon-average demand. 6. Lead-time rule OVERLAP vs CONTAINED; `Plan_Start_Date` for Nov/Dec; opening RM cut date. 7. Material data gaps in PSI; ABUJA PLUS PPP / BOM; BOM status 4. 8. Production minimum (BRAIDS 7M) below minimum in more months because line caps bind. 9. Safety stock days 30 and 1.3× ceiling remain placeholders.

## 15. WORKING RULES
Disclose assumptions before numbers move; never silently pick. Verify before claiming; say what was and wasn't verified (**Excel**; builder not re-run since v1.3). Own corrections. Never present a guess as data. Planner-first outputs. Don't expand scope silently — new constraints/parameters go into the input workbook and this document. Never hard-code months. Check merged ranges (no overlaps) and links before delivering an output workbook.

## 16. PROJECT FILES (final set)
| File | Role |
|---|---|
| `moz_rsa_solver_lines.py` | **Current solver (v2.2)**: plant flags + lines + cover logic + DOS + overtime + cover bands + PSI views + loss colours + Dashboard v2.1. |
| `build_moz_rsa_input.py` | Month-on-month builder (unchanged; test Cover_Band_* carry-forward on the first Dec run). |
| `MOZ_RSA_WPP_Input_v0_16_Nov26_Bands8.xlsx` | Current input (use as `<previous_input>` for Dec). |
| `MOZ_RSA_WPP_Nov26_v22_OT_Unconstrained.xlsx` / `_Constrained.xlsx` | Nov plans (reference). |
| `CHANGE_NOTE_v1_4_line_capacity.md`, `CHANGE_NOTE_v1.3_plant_flags.md` | Earlier notes (keep). |
| `MOZ_RSA_WPP_Project_Instructions_v1_4.md` | This document (replaces v1_3). |
**Retire:** `CHANGE_NOTE_v1_7_line_views.md`, `CHANGE_NOTE_v1_8_cover_bands.md` (history is in §WHAT CHANGED above), inputs v0_14 / v0_15, outputs v17–v21, `moz_rsa_solver_buy.py`, `normalize_moz_rsa_input.py`.
