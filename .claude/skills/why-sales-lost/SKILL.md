---
name: why-sales-lost
description: Explain why sales were lost or why a SKU is at 0 days or below target cover, with the cause bucket, colour code and what fixing it would release. Use for "why was X lost", "why is SKU Y at 0 days", "what limits the plan", "what would we gain if we fixed Z".
---

# Why sales are lost

Answer from `Loss_Explainer`, `Material_Bottlenecks`, `FG_Production_Plan`, `Line_Utilisation`, `Capacity_Plan`, `Cover_Bands`. Never from memory.

## Buckets and colours
DATA (ROSE; no PPP, no BOM, no plant flag, material data missing) | SUPPLY (ORANGE; RM/PM short inside lead time) | ALLOCATION (ORANGE; shared stock between SKUs) | CAPACITY (PURPLE; line at cap, plant at manpower cap, overtime) | TARGET, INVENTORY, ASSUMPTION, MODEL, OTHER (ROSE).
Root-cause order the solver uses: hard material shortage, shared stock, line at cap (>= 99 % incl. overtime), plant at manpower cap, other.
Dashboard colours: ORANGE = RM/PM, PURPLE = capacity, ROSE = data or other.

## Attribution is not recovery
A bucket says where the loss is attributed, not what fixing it returns. For recovery quote the solver-tested numbers in `Material_Bottlenecks` ("Released if Fixed Alone", Constrained plan) and, when asked, run a what-if. Never add up bucket figures as if they were recoverable.

## A SKU at 0 days (or below the safety floor)
1. `FG_Production_Plan` for the SKU: Opening, Production per plant, Closing, DOS row, Demand Loss.
2. `Loss_Explainer` for the SKU: lost units and bucket per month.
3. Line type and its load: `Line_Utilisation` (a line at 100 % with sales leaves nothing for cover: sales rank above cover, and overtime is never opened for cover).
4. Constrained plan: `Material_Bottlenecks` and `Component_Traceability` for the SKU's components (is a component's balance 0 inside the lead time?).
5. Cover bands: `Cover_Bands` shows how many SKUs sit below each band; every SKU is lifted to band n before any SKU goes towards band n+1.
State the chain in order: demand, opening stock, what capacity or material allowed, closing stock, days.

## Golden example (November run, reference outputs)
SUPER N. LOOK COL 39 (SAP 40046545) ends December at 0 days: the Yaki line is 100 % at all plants (Line_Utilisation, Dec), and sales rank above cover, so December production equals December demand (196,934) and nothing is left for any closing stock. In the Constrained plan the SKU is also RM/PM-blocked in November: PP BOBBIN T-TYPE #39 (10010670) is short by about 8.7K for this SKU, so its November loss (about 115K, SUPPLY / orange) comes from material, not capacity.

Corrected after the first live run: an earlier wording said overtime "recovers 570,559 lost December units" for this SKU. That is wrong. 570,559 is the December "Lost - data gap / not planned" total over ALL SKUs (Dashboard K19). This SKU loses 0 units in December. Also do not quote a "2-day floor of about 3,150 units" unless a sheet row shows it for this SKU. Check each part against the sheets before repeating it for another run.

## Always
Say which plan, name the bucket and colour, show how each figure is computed, name what was not checked.
