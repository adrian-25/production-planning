---
name: read-the-dashboard
description: Walk a planner through a solver output workbook in the Dashboard's lever order and drill down to the right sheet. Use for "how did the plan come out", "summarise the run", "what should I look at first", or any question about KPIs, fill rate, cover, overtime, additional manpower.
---

# Read the dashboard

Start with `session_state` to find the run, then `query_output` on `Dashboard` (raw rows 7 to 60). Quote what the sheet says; never recompute from memory.

## Lever order (top to bottom is the order the solver spends levers)
1. KPI tiles (row 7 labels, row 8 values, row 9 detail): service (fill %), BRAIDS lines at cap, overtime, additional manpower, SKUs at 0 days, RM/PM lost, data gaps, months below minimum.
2. **A Service**: units by month (demand, production, lost by cause), top-12 SKU drops.
3. **B Capacity**: manpower vs base (Capacity_Plan), line utilisation (Line_Utilisation), overtime (Overtime_Plan).
4. **C Cover**: SKUs below each cover band (Cover_Bands), "0 OUT" stock-outs.
5. **D Material**: RM/PM shortages in lead time (Material_Bottlenecks) - Constrained plan only has solver-tested "released if fixed".
6. **E Act on these**: top items for the planner (Concern_Center).
7. **F Checks**: validation checks in Run_Metadata (PASS, REVIEW, FAIL).

## Drill-down map
SKU: `FG_Production_Plan` (filter on SKU Code; rows Opening, Production, per plant, Closing, DOS). Loss: `Loss_Explainer`. Component: `Material_Bottlenecks`, `Component_Traceability`. Plant: `Capacity_Plan`. Lines: `Line_Utilisation`, `Line_Production`. Cover: `Cover_Bands`.

## Fixed definitions to quote
- Fill % = 1 - lost units / demand (summed over the solved SKUs). Lost units = Stage 1 optimum of the LP.
- When you explain a fill rate, state the total lost units (the shortfall) as the sheet gives it: Executive_Summary "Total shortfall" (the Dashboard tile detail shows it rounded, e.g. 1.7M). Do not add the cause rows yourself to get a total; show the three cause rows as the breakdown beside it.
- Counts of P1/P2/P3 concerns: read the `Concern_Center` sheet itself (query_output, columns Priority and Count). The Dashboard card text only points to it; say which sheet the number came from.
- Days of cover (DOS) = closing stock / next month's demand x 30; the last month uses the horizon-average demand. "0 OUT" means 0 days.
- Safety floor = Safety_Stock_Days / 30 x next month's demand; cover bands use the same rule with their own days.
- Unconstrained plan: RM/PM only flagged. Constrained: RM/PM enforced inside each component's lead time.

## Rules
- Material views carry the banner "Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN". Repeat it when you discuss material.
- Say which plan (Unconstrained or Constrained) every number is from.
- Say what you read and what you did not (for example: not opened in Excel).
- Cite sheet and row so the planner can click through.
