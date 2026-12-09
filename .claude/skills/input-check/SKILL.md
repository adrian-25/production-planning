---
name: input-check
description: Check and explain a MOZ/RSA input workbook before any run. Use when the planner gives or names an input file, asks "is this input OK", asks what is unconfirmed, what Input_Checks P1/P2/P3 mean, or before the first run of a month.
---

# Input check

Answer from the tools, not from memory. Never fix, guess or fill anything.

## Steps
1. `inspect_input` on the file: horizon (read from the `Demand_Forecast` month headers, never assumed), SKU and demand counts, `Run_Control` rows with `Confirmed = N`, `Input_Checks` counts by priority.
2. `validate_input`: report every ERROR first, then WARN, then INFO. An ERROR means the solver will crash or silently plan the wrong thing; say so in those words and do not offer to run.
3. If `inspect_input.synthetic` is true, say in the first sentence that the input is SYNTHETIC test data and not a PSI build.

## How to read the findings
- V04 BOM codes stored as text: the solver matches BOM by number, so SKUs get no BOM and material feasibility is silently empty. Looks clean, is wrong.
- V05 text in a numeric cell: the solver can crash or read 0.
- V16 opening-stock header names a month other than the first horizon month: ask the planner which month the values are for.
- V02 stray column after the last month: ignored by the solver; ask the planner to remove it.
- V06 formulas: the solver reads cached values; edits by script need the formulas replaced by values first.
- V14 synthetic input.

## Input_Checks priorities (written by the builder, listed in Concern_Center)
- P1 must resolve before the plan is trusted (new SKU with no plant flag, SKU with no PPP, hair SKU with no SAP code, SKU with no BOM).
- P2 review (BOM from an older source, duplicate BOM line, plant allowed without a line).
- P3 informational (non-hair FMCG rows, status-4 BOM lines, zero demand).

## What to raise with the planner
Every ERROR; every `Confirmed = N` row that changes the answer (opening stock source, working days, frozen-zone rule); open items the planner owns: plant flags for new SKUs, PPP rows, BOM gaps. Say what is assumed before any number moves.

## Explain the numbers
For each count say where it comes from (sheet and column). Example: "demand 40,722,648 = sum of Dec to Mar columns of `Demand_Forecast` for the 404 rows that match `SKU_Master`; 69 other rows are excluded and listed in `Input_Checks`."
