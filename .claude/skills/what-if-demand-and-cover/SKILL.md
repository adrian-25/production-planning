---
name: what-if-demand-and-cover
description: Apply and evaluate a demand, opening-stock, safety-stock, cover-band or plant-eligibility what-if. Use for "forecast for SKU X is +20 % in January", "opening FG of Y is wrong", "set safety stock to 20 days", "change cover bands", "allow SKU Z at Nampula".
---

# What-if: demand, cover, eligibility

## Input cells (allowlist, key in brackets)
- `Demand_Forecast` [SAP_Code, Country]: month columns named like `Jan 2027`. Read the horizon from the headers; never assume months.
- `Opening_Inventory_FG` [SAP_Code, Country]: `Opening_Qty_<Mon><Year>`.
- `Plan_Policy` [Parameter]: `Safety_Stock_Days` (30), `Inventory_Cap_x_SS` (1.3), `Cover_Band_<n>_Days` (each > 0 and < Safety_Stock_Days; the tool refuses otherwise).
- `SKU_Master` [SAP_Code, Country]: plant flags `BML`, `BEIRA`, `NAMPULA` (YES / NO). Eligibility = flag YES AND market rule (RSA market only at BML) AND a PPP row at that plant AND complete material data. The tool cannot add PPP rows: if a PPP row is missing, say so and ask the planner.

## Definitions to quote
Safety floor of SKU s in month m = Safety_Stock_Days / 30 x demand of month m+1 (last month: horizon-average demand). Cover band floor: same with the band's days. Objective order: lost sales, overtime, cover bands in ascending order (every SKU reaches band n before any goes towards n+1), safety shortfall, additional MP, inventory, MP. Cover bands change where stock sits, not lost sales; sales rank above cover.

## Procedure
1. `query_input` to read the current row (a SAP code can exist for both countries: filter on both). 2. Say the assumption out loud (absolute or percent; which months). Percent changes: never compute them yourself; give `new` as `{"scale": 1.2}` (or `{"add": 500}`) and the tool computes it from the cell, one change per cell. 3. `propose_changes` (`source: "user_stated"`), human approval, `apply_changes`. 4. `run_solver` preview for both inputs; `compare_runs`. 5. Explain: lost units, fill %, SKUs at 0 days, plan mode. For bands or safety-stock days a full run gives `Cover_Bands`.

## Cautions
Demand rows with no SKU_Master row are excluded (listed in Input_Checks): changing them changes nothing. A changed demand with no change in capacity shows up as lost sales in a later month or as lower cover; say which. Plant-flag changes narrow or widen where a SKU can be made; they do not add PPP or line capacity.
