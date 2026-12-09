---
name: what-if-material
description: Apply and evaluate a raw-material or packing-material what-if - a receipt that is late, short or cancelled, a stock correction, a lead-time change, or the frozen-zone rule. Use for "RM X arrives late", "supplier delivers half", "stock is lower than the PSI shows", "what if lead time is 60 days".
---

# What-if: material

Material effects show in the **Constrained** plan only. The Unconstrained plan only flags shortages and must not move; if it moves, something is wrong - say so.

## Where the numbers live (input workbook, never the output)
- `Material_Master` (key `Component`, a number): `Receipts_<Mon>` (one column per horizon month), `Opening_Stock_<Mon><Year>`, `Lead_Time_Days`.
- `Material_Policy` (key `Parameter`): `Frozen_Month_Rule` (OVERLAP = a month is frozen if any part is inside the lead time; CONTAINED = only months that end inside it) and `Plan_Start_Date` (day 0 of every lead time).
Requirement formula: `production x BOM qty x (1 + Scrap_Pct/100) / Conversion_Factor`. Enforced rule: cumulative requirement <= opening stock + cumulative receipts, for every month inside the component's lead time.

## Dates and units: the model is monthly
The solver reads one receipt figure per month and has no day-level receipts. When the user gives days or a deadline ("due the 10th, now the 15th", "550 kg by the 8th"):
- Say first, in plain words: "The model plans in months, so I can only move a receipt between months."
- Both days in the same month: the monthly input does not change. Say that no cell moves and that the plan will not change; do not propose an empty change.
- Days in different months: move the quantity to the later month as in step 3 and say the day itself is not modelled.
- A deadline inside a month ("by the 8th") cannot be tested; say so and offer the closest monthly what-if (receipt in this month or next).
- Read the unit of the component from `Material_Master` (for example G for grams) before using a quantity. If the user's unit differs (kg against G), state the conversion you will use and let them confirm it; never convert silently.

## Procedure
1. Identify the component: `query_input` on `Material_Master` (filter `Component` or `Description contains`). Read the current `old` values. If several rows match, ask.
2. State the assumption out loud before anything moves. Example: "I will move the whole 22,881 November receipt to March; total quantity unchanged; lead time and rule unchanged." If the user did not give a quantity or month, ask. Never invent one.
3. `propose_changes` with `source: "user_stated"` (or `psi` / `planner_decision`). One change per cell, `old` exactly as read (blank = null). Delay = Receipts_<old month> down and Receipts_<new month> up by the same quantity. Show the diff to the user. The change is written only after a human approves `apply_changes`.
4. After apply: `run_solver` preview for the base input and the changed input (mode both). Then `compare_runs` for Constrained and for Unconstrained.
5. Report: Constrained fill and lost units before and after; Unconstrained unchanged (say so); which month. Offer a full run (about 6 to 7 minutes, needs approval) to get `Material_Bottlenecks` ("Released if Fixed Alone"), cause buckets and the SKU list. After a full run, `query_output` on `Material_Bottlenecks` must name the component; if it does not, say that.
6. Repeat the mandatory banner: "Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN".

## Never
Edit an output workbook; change a cell outside the allowlist (the tool refuses); set a stock or receipt figure the user did not state; claim the PSI cut date or lead time is right (open items: lead-time rule OVERLAP vs CONTAINED, `Plan_Start_Date`, opening RM cut date).
