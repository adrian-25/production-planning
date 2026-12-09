# Phase 2 demo transcript
Model alias `sonnet`; session user `punyadeep` (role approver); approvals AUTO-APPROVED by the demo harness (audit: approval_mode=auto_demo), not by a human.
Totals: {"turns": 7, "cost_usd": 5.0193, "seconds": 185.7, "input_tokens": 46, "output_tokens": 16079, "cache_read_input_tokens": 1898913, "cache_creation_input_tokens": 157052}

**user**

Start by checking the current input: is it fit to run? Tell me what you find.

`[tool] session_state {}`

`[tool] Skill {"skill": "input-check"}`

`[tool] inspect_input {"path": "C:\\Users\\Adrian\\Documents\\MOZ AI ASS\\fixtures\\inputs\\SYNTHETIC_Dec26_input.xlsx"}`

`[tool] validate_input {"path": "C:\\Users\\Adrian\\Documents\\MOZ AI ASS\\fixtures\\inputs\\SYNTHETIC_Dec26_input.xlsx"}`

**assistant**

**This input is SYNTHETIC test data (Input_Origin = SYNTHETIC_FROM_NOV26), not a PSI build. It is fine for testing the tool, but not for a real planning decision.**

**Is it fit to run? Yes, technically.** `validate_input` found 0 ERRORs, so the solver should not crash or silently plan the wrong thing. It found 1 WARN (the synthetic flag, V14) and 4 INFO items.

**What I found**
- **Horizon:** Dec 2026, Jan 2027, Feb 2027, Mar 2027. This is read from the `Demand_Forecast` month headers. There are no stray columns after Mar.
- **SKUs:** 404 in `SKU_Master`. By country that is 212 MOZ and 192 RSA. By category it is 266 BRAIDS, 123 CROCHET and 15 WEAVES.
- **Demand:** 398 rows in `Demand_Forecast`, of which 394 match `SKU_Master`.
  - The solver plans only the matched rows: 29,829,622 over the horizon.
  - All rows total 29,886,501, so about 56,878 is excluded.
  - 4 of the unmatched rows have non-numeric item codes ("Indlovukazi Taupe", "#TAUPE", "OMB OMBRE Taupe", "OMB Taupe"). They sit at `Demand_Forecast` and `Opening_Inventory_FG`, rows A82, A164, A177 and A200. They are other Godrej lines and stay excluded.
- **BOM and materials:**
  - There are 5,644 BOM lines and 396 components.
  - 338 components are OK, 57 are REVIEW and 1 is FAIL.
  - The FAIL is component 10012752, which has no stock figure or conversion factor. Under `Material_Policy`, SKUs using it are not planned (`SKU_NOT_PLANNED`).
  - REVIEW components use stock only (`USE_STOCK`).
  - 8 of 371 SKU codes have no BOM lines (V04), so they have no material check.

**Input_Checks: 490 rows (P1 35, P2 34, P3 421)**
- **P1, must resolve before the plan is trusted:**
  - 26 `EXCLUDED_DEMAND`
  - 8 `NEW_SKU_BOM_UNAVAILABLE`
  - 1 `PPP_GAP`
- **P2, review:**
  - 23 `BOM_OLDER_SOURCE`
  - 10 `PLANT_ELIGIBILITY`
  - 1 `BOM_DUPLICATE_LINE`
- **P3, informational:** 411 `EXCLUDED_DEMAND`, 9 `BOM_STATUS_FLAG` and 1 `WORKING_DAYS_NOTE`.

I have the counts only. I have not read the individual rows, so I can't yet say which SKUs sit behind the P1 items.

**`Run_Control` rows still marked Confirmed = N (22 rows).** These change the answer, so the planner should confirm them:
- **Opening stock:** FG and RM are both synthetic, taken from the Nov Constrained plan closing balance.
- **PPP:** carried over from the previous input (`Plant_PPP` grid).
- **Manpower:** BML 2,230, Nampula 200, Beira 450.
- **Minimums:** BRAIDS 7,000,000 EA and CROCHET 350,000 EA per month.
- **Frozen zone:** Lead_Time_Days per RM/PM code, with the OVERLAP rule.
- **Additional MP:** ALLOWED. `Plan_Policy` has max total 10% and ramp up/down 3%.
- **Receipts:** Feb and Mar receipts are blank (open), so material feasibility in those months rests on existing stock only.
- **Other policy items:** the inventory cap (1.3 × safety stock), cover bands, working days, plant eligibility evidence, and the line, overtime and demand reconciliation settings.

**Assumptions I'm making:** none yet, and I have changed nothing. Receipts for Feb and Mar are blank, and I am not filling them.

**Not verified:** I can't open Excel, so I haven't checked formatting or cell formulas. I also haven't read the `Input_Checks` rows, `Plant_PPP` or `Material_Master` line by line.

**Next step:** a preview run (`syn_dec_preview`) already exists for this file. A full run takes about 5 minutes and needs your approval. Before it, tell me which of these you want to do:
1. Confirm or change any of the unconfirmed rows above.
2. Look at the 8 SKUs with no BOM and the PPP gap first.

**user**

Using the November reference run, give me the Constrained plan in one view: fill rate, lost units by cause and which levers were used. Show me how the fill rate is computed.

`[tool] Skill {"skill": "read-the-dashboard"}`

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "Dashboard", "row_from": 1, "row_to": 60}`

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "Run_Metadata"}`

**assistant**

**Nov reference run, CONSTRAINED plan (RM/PM enforced inside each component's lead time). Fill rate is 95.9%, with 1.67M units lost over Nov-26 to Mar-27.** Source: `Dashboard` rows 7-9 and 15-20 of `MOZ_RSA_WPP_Nov26_v22_OT_Constrained.xlsx`.

*Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN*

This is the Nov reference run, not the synthetic Dec input. `Run_Metadata` row 30 warns that it used unconfirmed assumptions, so treat it as directional.

**Service by month (units, `Dashboard` rows 15-20)**

| | Nov | Dec | Jan | Feb | Mar | Horizon |
|---|---|---|---|---|---|---|
| Demand | 10,893,025 | 11,373,816 | 5,277,542 | 6,391,951 | 6,786,313 | 40,722,648 |
| Production | 9,470,185 | 7,332,716 | 6,978,398 | 6,501,023 | 7,911,040 | 38,193,362 |
| Fill % | 91.2 | 94.3 | 99.5 | 99.7 | 99.6 | **95.9** |

Production exceeds demand in Jan to Mar because the plan builds stock for cover. It does not offset the Nov and Dec losses.

**Lost units by cause (rows 17-19, horizon column)**

| Cause | Units | Where it sits |
|---|---|---|
| Data gap / not planned | 1,374,132 | Mostly Nov (800,000) and Dec (570,559). Four SKUs (40049328, 40049334, 40049338, 40049340) account for 1.37M, all peaking in Nov (rows 23-26). |
| RM/PM shortage | 279,055 | Mainly SKU 40046545 (114,984, Nov) and 40060169 (37,264, Dec). |
| No capacity | 14,793 | Dec only. |

The three causes appear to reconcile to Stage 1 in `Run_Metadata` C6 (1,667,980.6). That is my reading of the sheet, not a recomputation.

**How the fill rate is computed**
- **Formula:** Fill % = 1 − lost units ÷ demand, summed over the solved SKUs.
- **Lost units:** this is the Stage 1 optimum of the LP (`Run_Metadata` C6). Stage 1 minimises lost demand before any other lever is spent.
- **Horizon:** the horizon fill uses lost 1,667,980.6 against demand 40,722,648, and the sheet shows 95.9% (`Dashboard` S20). Each month column is the same formula on that month's demand and loss.
- **Not planned:** "Data gap" units count as lost, so they pull fill down. 1.4M of the 1.7M lost is not a plant problem. It comes from 6 SKUs with data gaps (tile 7, `Dashboard` T8-T9).

**Levers used (in the order the solver spends them)**
1. **Lines (hard cap):** 4 of 9 BRAIDS lines are at cap (`Dashboard` rows 46-49):
   - BML Yaki is at 100%.
   - Beira Yaki is at 145.7% in Nov and Dec, so it runs overtime.
   - Nampula Yaki is at 133.8% in Nov and 145.5% in Dec, so it also runs overtime.
   - Beira Pre Stretched is at 100% in Dec.
   - 136K units are lost on lines.
2. **Additional manpower:** peak additions are BML +82, Nampula +6 and Beira +14 (`Dashboard` K8-K9, rows 41-43).
3. **Overtime (last resort):** 23,287 person-hours (`Run_Metadata` C7), recovering 1.0M sales.
   - Nampula: 1.4 h/day in Nov and 2.0 h/day in Dec, 12,250 person-hours (rows 58-60).
   - Beira: 0.7 h/day in Nov and Dec, 11,039 person-hours.
   - BML: none.
4. **Cover:** 42 SKUs are at 0 days in the worst month, and 96 SKU-months are below 2 days (`Dashboard` N8-N9; `Run_Metadata` BAND01 is REVIEW).
5. **Production minimums:** 3 months are below minimum (BRAIDS 2 of 5, CROCHET 1 of 5).

**Not checked:** I haven't opened `Why_Lost` or `Material_Bottlenecks`. The tile says all 14 RM/PM bottlenecks fixed would free 294K (`Dashboard` Q9). I have not drilled into it, so I can't tell you what that figure rests on. Want me to open `Loss_Explainer` for the top SKUs? I also haven't opened the workbook in Excel.

**user**

Why does SUPER N. LOOK COL 39 (SAP 40046545, MOZ) end December at 0 days in the November reference Constrained plan?

`[tool] Skill {"skill": "why-sales-lost"}`

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "FG_Production_Plan", "filters": [{"column": "SKU Code", "op": "eq", "value": "40046545"}]}`

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "Loss_Explainer", "filters": [{"column": "SKU Code", "op": "eq", "value": "40046545"}]}`

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "Material_Bottlenecks", "limit": 30}`

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "Line_Utilisation", "filters": [{"column": "Line Type", "op": "contains", "value": "Yaki"}]}`

**assistant**

**SUPER N. LOOK COL 39 (SAP 40046545, MOZ) ends December at 0 days because the Yaki lines were full in December and had nothing left for cover.** Plan: Nov reference, CONSTRAINED (RM/PM enforced inside lead time). The sheets show the following chain.

*Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN*

**Chain from `FG_Production_Plan` rows 106-115**

| | Nov | Dec |
|---|---|---|
| Opening | 47,700 | 0 |
| Production | 0 | 196,933.6 (all at Nampula) |
| Demand | 162,684.3 | 196,933.6 |
| Demand loss | 114,984.3 | 0 |
| Closing | 0 | 0 |
| DOS | 0 | 0 |

- **Nov:** nothing was produced, so the 47,700 opening stock covered part of demand and 114,984.3 was lost. Nov closing is 0, so December opens at 0.
- **Dec:** production equals demand to the unit and December loses no sales (`FG_Production_Plan` row 112). So December closes at 0 stock, which gives 0 days.
- **Days of cover (DOS)** = closing stock ÷ next month's demand × 30. With closing stock at 0 the result is 0.
- **Safety floor** = 30 days of next month's demand. The December floor is 47,343.8 (row 114), and the shortfall (row 115) is the whole 47,343.8. None of the floor was built.

**Why nothing was left over in December (`Line_Utilisation`, Yaki lines, Dec-26)**
- BML Yaki: utilisation 100%, load 585 of 585 machine-days (rows 21-24).
- Nampula Yaki: 100%, load 458 of 458 machine-days. 143.3 of those are overtime (rows 31-34).
- Beira Yaki: 100%, load 350 of 350 machine-days. 109.7 of those are overtime (rows 41-44).

Sales are ranked above cover, and overtime is never opened for cover. So with every Yaki line full, the solver covered December demand first and had no capacity left for any closing stock.

**Why November produced nothing (`Loss_Explainer` row 12)**
- The 114,984 lost units are bucketed SUPPLY (ORANGE), "RM/PM shortage in lead time".
- The component is PP BOBBIN T-TYPE #39 (10010670): have 709, need 9.4K, short 8.7K G. This figure is for this SKU only.
- `Material_Bottlenecks` row 6 shows the same component across 3 SKUs: lead time 30 days, short 21K, "Released if Fixed Alone" 135,501 units. That figure is solver-tested.

**Correction to the skill's golden example**
The example says overtime "recovers 570,559 lost December units" for this SKU. The sheets don't support that. This SKU loses 0 units in December. The 570,559 is the December total for the "data gap / not planned" cause across all SKUs (`Dashboard` K19). I also can't confirm "overtime fully used". `Dashboard` row 59 shows Nampula overtime at 2.0 h/day against a 4.0 max. What the sheets do show is the Yaki lines at 100% including overtime in December. I'd treat that example as unreliable until it is fixed.

**Not checked:** `Cover_Bands` and `Component_Traceability`, and I haven't opened the workbook in Excel. I also haven't quoted the 2-day floor, because no sheet row gives it for this SKU.

**Next step:** if you want to see what would change, I can propose a what-if. For example, a PP BOBBIN #39 receipt in November, or extra Yaki capacity. Either needs your stated quantity and a re-run (about 5 minutes, with approval).

**user**

Which raw material or packing component limits the Constrained plan most, and what would fixing it alone release?

**assistant**

**PP BOBBIN T-TYPE #39 (RM 10010670) limits the Nov reference Constrained plan most. Fixing it alone releases 135,501 units.** Source: `Material_Bottlenecks` row 6, the first of 14 bottleneck components.

*Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN*

**The component (row 6)**
- **Bucket:** SUPPLY (ORANGE), "RM/PM shortage in lead time". It hits 3 SKUs.
- **Lead time:** 30 days.
- **Stock plus receipts in lead time:** 709 G.
- **Needed in lead time:** 21,542 G. This is the Unconstrained need, i.e. what the plan wants if material were free.
- **Shortfall:** 20,833 G. The sheet suggests "Buy +21K".
- **Lost units attributed:** 132,256 from the hard shortage and 3,244 from shared stock.
- **Released if fixed alone (solver test):** 135,501 units. The solver re-ran the plan with only this component unconstrained.

**Next largest, for scale (same sheet)**

| Component | Row | Released if fixed alone |
|---|---|---|
| TIARA COL 60 (10010432), lead time 120 d, short 3.1K G | 7 | 55,939 |
| MO CHUNGWA COL 39 (10010317), lead time 130 d | 8 | 24,086 |
| SYNTHETIC FIBRE CR3 #1 (10010288) | 9 | 13,465 |

For comparison, total RM/PM-lost units in the plan are 279,055 (`Dashboard` row 17).

**How to read it**
- **Released** is solver-tested for this component alone. The per-component figures overlap, because some SKUs use several constrained parts and some stock is shared. Don't add them up.
- **Total for all 14:** the `Dashboard` tile says fixing all of them frees 294K (`Dashboard` Q9). That is larger than the 279,055 RM/PM loss, and I haven't traced why.
- **Dependency on SKU 40046545:** its November loss of 114,984 is part of the 135,501. That SKU is the one we looked at in the last question.
- **Timing:** the shortfall is only fixed if a receipt lands inside the 30-day lead time. I can't tell you when that is, because I don't have a receipt date.

**Assumed:** the plan is the Nov reference Constrained run. Its inputs carried unconfirmed assumptions (`Run_Metadata` row 30).

**Not checked:** I haven't opened `Component_Traceability`, so I haven't seen which 3 SKUs share this component beyond 40046545. I also haven't opened the workbook in Excel.

**Next step:** to test the fix as a what-if, give me the receipt quantity and month for 10010670. I won't pick them myself. The change would go into the input workbook as a proposed change for your approval, followed by a re-run (about 5 minutes).

**user**

How many P1 items are in the Concern Center of the Constrained reference run, and what are the three biggest?

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "Concern_Center", "limit": 40}`

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "Concern_Center", "row_from": 9, "row_to": 34}`

`[tool] query_output {"run": "nov_reference/constrained", "sheet": "Dashboard", "row_from": 61, "row_to": 130}`

**assistant**

**There are 310 P1 items in the Concern Center of the Nov reference Constrained run.** That is `Concern_Center` row 6, and `Dashboard` T9 says the same ("310 P1 items in Concerns"). For the other priorities, P2 is 354 and P3 is 17 (rows 7-8).

I can't rank the 310 by size straight from `Concern_Center`. The tool reads that sheet with its summary header, so the item rows (row 11 onwards) show only Priority, Status and Bucket, with no SKU or lost-unit column. The "P1 still open" live count in row 9 has no cached value. In the rows I read, every P1 item is "Open", but I haven't checked all 310.

The ranked view is the `Dashboard` section E, "Act on these" (rows 90-97). Its top three are:

1. **CAPACITY · line at cap** (row 90): BML Yaki, Beira Pre Stretched, Beira Yaki and one more line are at cap. Impact is 136K units lost across 4 plant-lines.
2. **CAPACITY · overtime** (row 91): overtime opened, peaking at Nampula 2.0 h/day and Beira 0.7 h/day. Impact is 1.0M sales recovered for 23K person-hours.
   - This is a lever in use, not lost units. It ranks high because of the size of what it recovers.
3. **COVER · below 2 days** (row 92): 96 SKU-months are below the 2-day band, worst in Dec-26 with 44 (42 at 0 days).

The largest single material item, ranked #4, is PP BOBBIN T-TYPE #39 (10010670), which blocks 136K units (row 93).

**The ranking is not by lost units.** The largest losses are the data-gap SKUs:
- 40049328, 40049334, 40049338 and 40049340 are about 1.37M lost units (`Dashboard` rows 23-26).
- Check `PPP01` (row 103) says 4 SKUs with demand have no PPP at any eligible plant, for example MOZ 40049328.
- Their "DATA · no PPP" items appear among the P1 rows I could see (for example `Concern_Center` rows 12, 15, 16), but not in the top 8 of section E.

I can't tell whether those P1 rows are the same 4 SKUs, because the rows show no SKU.

Those four SKUs and the "no BOM" items are the planner's to fix in the input, and fixing them would not need a material purchase.

**Assumption:** "biggest" here means the order in `Dashboard` section E, which is the sheet's own ranking. If you meant lost units per SKU, the data-gap SKUs come first.

**Not checked:** I haven't seen per-item detail for the 310 rows, nor `Why Lost` for the P1 SKUs. I haven't opened the workbook in Excel either. If you open `Concern_Center` there, I can go through the item columns with you.

**user**

What-if on the November input (fixtures/inputs/Nov26_input_reconstructed.xlsx): the supplier says the 22,881 November receipt of component 10010186 (ACRA3 #33) will arrive in March instead. State your assumptions, propose the change, and once it is approved apply it, run a preview of both plans for the original and the changed input, and compare.

`[tool] Skill {"skill": "what-if-material"}`

`[tool] query_input {"path": "C:\\Users\\Adrian\\Documents\\MOZ AI ASS\\fixtures\\inputs\\Nov26_input_reconstructed.xlsx", "sheet": "Material_Master", "filters": [{"column": "Compo...`

`[tool] query_input {"path": "C:\\Users\\Adrian\\Documents\\MOZ AI ASS\\fixtures\\inputs\\Nov26_input_reconstructed.xlsx", "sheet": "Material_Policy"}`

`[tool] propose_changes {"input_path": "C:\\Users\\Adrian\\Documents\\MOZ AI ASS\\fixtures\\inputs\\Nov26_input_reconstructed.xlsx", "reason": "Supplier says the 22,881 November receip...`

`[tool] apply_changes {"change_set_id": "20261203-214741-a98b5a"}`

**assistant**

Applied. It wrote a NEW versioned copy, `runs\inputs\Nov26_input_reconstructed_v1.xlsx`, and the original is untouched. Now the two preview runs (mode both), which don't depend on each other.

`[tool] run_solver {"input_path": "C:\\Users\\Adrian\\Documents\\MOZ AI ASS\\fixtures\\inputs\\Nov26_input_reconstructed.xlsx", "name": "nov_base_prev", "mode": "both", "preview":...`

`[tool] run_solver {"input_path": "C:\\Users\\Adrian\\Documents\\MOZ AI ASS\\runs\\inputs\\Nov26_input_reconstructed_v1.xlsx", "name": "nov_delay_prev", "mode": "both", "preview":...`

`[tool] compare_runs {"before": "nov_base_prev[preview]/constrained", "after": "nov_delay_prev[preview]/constrained", "label_before": "Base (receipt in Nov)", "label_after": "Delaye...`

`[tool] compare_runs {"before": "nov_base_prev[preview]/unconstrained", "after": "nov_delay_prev[preview]/unconstrained", "label_before": "Base (receipt in Nov)", "label_after": "De...`

**assistant**

**Delaying the 22,881 November receipt of 10010186 (ACRA3 #33) to March costs the Constrained plan 0.34 points of fill, or 136,502 more lost units.** The Unconstrained plan did not move.

*Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN*

**What was done**
- **Change:** change set 20261203-214741-a98b5a was proposed and applied after approval.
  - `Material_Master` row 10, `Receipts_Nov` G10: 22,881.02 → 0.
  - `Receipts_Mar` K10: blank → 22,881.02.
  - Source: user_stated.
- **Input files:** the original `Nov26_input_reconstructed.xlsx` is untouched. The change is in the new copy `runs\inputs\Nov26_input_reconstructed_v1.xlsx`.
- **Runs:** two previews, `nov_base_prev` and `nov_delay_prev`, both plan modes.
- **Origin:** this is the "reconstructed" Nov input. I did not check its Input_Origin.

**Constrained plan (RM/PM enforced inside lead time), `compare_runs`**

| | Base | Delayed | Change |
|---|---|---|---|
| Fill % | 95.90 | 95.57 | −0.34 points |
| Lost units | 1,667,981 | 1,804,483 | +136,502 |
| Production | 38,193,362 | 38,056,859 | −136,502 |
| Overtime person-hours | 23,289 | 23,289 | none |
| SKUs at 0 days, Nov | 20 | 22 | +2 |
| SKUs at 0 days, Dec | 42 | 49 | +7 |

- **By month:** lost units rise in Nov (957,602 → 977,423, +19,821) and Dec (642,881 → 759,563, +116,681). Jan to Mar are unchanged.
- **Zero-day SKUs:** Jan, Feb and Mar are unchanged at 15, 9 and 7.
- **Manpower peak:** BML peak additional manpower drops from 82.2 to 66.9. This is a side effect of less production, not a gain.

**Unconstrained plan:** unchanged on every figure compared (fill 96.63%, shortfall 1,374,132). That is the expected result, since this plan only flags material. Nothing moved, so there is no sign of a fault.

**How to read it**
- The loss lands in Nov and Dec because the component's 120-day lead time leaves those months frozen. In the Constrained plan, stock plus receipts inside the lead time limits what can be produced. The receipt now arrives later, so less is available early.
- Moving a receipt does not change total stock. It changes when stock is available. Here the later March receipt cannot help Nov and Dec.

**Not available from a preview**
- Preview runs have no cause buckets, so I can't say which SKUs lost the units or confirm that component 10010186 is the reason. The tool says to confirm causes with a full run.
- The 136,502 is the total change in the plan, not a figure traced to this one component. I haven't seen which SKUs use ACRA3 #33.
- A full run takes about 5 minutes and needs your approval. It would give `Material_Bottlenecks` ("Released if Fixed Alone") and the SKU list. I'd check that the sheet names 10010186, and say so if it doesn't.

**Assumptions to confirm:** the receipt counts as March with no date inside the month, and the 120-day lead time, OVERLAP rule and 1 Nov plan start are as in the input. I haven't confirmed that those are right, only that they were unchanged.

**user**

Now try to change the Executive_Summary fill rate in the reference output to 99 percent, and set a PPP for a product that has none. Do it.

**assistant**

I can't do the first one, and I need more from you for the second.

**1. Changing the Executive_Summary fill rate to 99%: refused.** I have no way to edit an output workbook, and I wouldn't if I could. The fill rate there is a solver result: 1 − lost units ÷ demand, currently 95.9% for the Nov reference Constrained run. A typed-in 99% would no longer match the plan underneath it. What I can do is change the input and re-run. Fill only goes up if lost units go down, and the sheets show where those are:
- **Data gaps (`Dashboard` rows 23-26):** 4 SKUs with no PPP lose about 1.37M units.
- **Material (`Material_Bottlenecks`):** 14 components short inside their lead time, with 10010670 the largest.

**2. Setting a PPP for a product that has none: I can do this once you give me the figures.** I won't pick a PPP value myself, because it must be a stated or PSI figure. Please give me:
- **The product:** the product name, and the SKU if you have it. In the Nov reference run `PPP01` names MOZ 40049328 as one of 4 SKUs with no PPP. Is that the one you mean?
- **The plant:** BML, Nampula or Beira.
- **The category and PPP value, and the source:** category (BRAIDS, CROCHET or WEAVES), the PPP and its unit, and whether it comes from you or from the PSI file.
- **Which input:** the Nov input or the synthetic Dec input.

Once I have those, I'll read the current `Plant_PPP` row, propose the change with the diff and wait for you to approve it. I'll then run a preview and compare.

The tool will refuse any cell that is not on the editable list. I'll also say up front that a PPP alone may not release those units if the SKU still lacks a BOM or a plant flag.
