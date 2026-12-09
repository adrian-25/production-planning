---
name: what-if-capacity
description: Apply and evaluate a capacity what-if - plant manpower, additional-manpower limits, overtime hours, BRAIDS line rates or line counts, PPP, production minimums. Use for "BML loses 100 people", "allow 15 % additional manpower", "no overtime in Beira", "Yaki line rate drops".
---

# What-if: capacity

## Model in one paragraph (quote it)
Per plant p, category c, month m: sum of production / PPP <= (MP + overtime) x working days. Per plant: sum over categories of MP <= Total_Manpower + additional MP. BRAIDS only: sum of production / (units per machine per hour x Hours_per_Day) <= lines x machines per line x working days (+ overtime running time). Lever order: base MP, pre-build, additional MP (ramp 3 % per month, ceiling 10 % of base), then overtime. Overtime opens only for sales that would otherwise be lost, never for safety stock or cover.

## Input cells (allowlist, key in brackets)
- `Plant_Manpower` [Plant]: `Total_Manpower`, `Max_Additional_MP`.
- `Plan_Policy` [Parameter]: `Add_MP_Max_Total_Pct`, `Add_MP_Max_Ramp_Up_Pct`, `Add_MP_Max_Ramp_Down_Pct`, `Additional_MP_Allowed`, `OT_Extends_Line_Capacity`.
- `Overtime` [Plant]: `Overtime_Allowed`, `Max_OT_Hours_per_Day`, `OT_Max_<Mon>`, `Normal_Hours_per_Day`.
- `Line_Types` [Line_Type]: `Lines_BML`, `Lines_BEIRA`, `Lines_NAMPULA`, `Machines_per_Line`, `Hours_per_Day`. `Line_Capacity` [Category, Product_Name]: `Units_per_Machine_per_Hour_BML` / `_WML`.
- `Plant_PPP` [Plant, Category, Product_Name]: `PPP_<Mon>`. `Production_Minimums` [Category] (a check, not a constraint).

## Procedure
1. `query_input` for the current value (`old`). 2. Say the assumption and the scope out loud (which plant, which months, absolute value or percent - ask if not stated). 3. `propose_changes` with the user's number (`source: "user_stated"`); the human approves `apply_changes`. 4. `run_solver` preview both inputs, `compare_runs` for both plans. 5. Explain with the numbers that moved: fill, additional MP peak by plant, overtime person-hours, SKUs at 0 days. A full run (needs approval) adds Capacity_Plan, Line_Utilisation and Overtime_Plan detail.

## Cautions to state
- Open planner items: whether machines run overtime hours (`OT_Extends_Line_Capacity`), 8.75 h normal shift, WML rate used for Beira and Nampula, additional MP working overtime. Say which one the result depends on.
- Overtime cannot recover material-limited sales; check the cause bucket before promising recovery.
- Line capacity applies to BRAIDS only; CROCHET and WEAVES are manpower-limited.
- Do not add PPP rows or line rows that do not exist: the tool cannot add rows; ask the planner.
