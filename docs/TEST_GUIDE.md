# Test the whole project, step by step

Use this to check that everything works. Each step says what to do and **what you should see**. Numbers marked (checked) were reproduced on 4 Dec 2026; "not checked" means I did not run that step, so a different result is a finding, not necessarily a bug.

## The sample inputs (already in `fixtures/inputs/`)

| File | What it is | Use it for |
|---|---|---|
| `Nov26_input_reconstructed.xlsx` | The November input, rebuilt from the November files. Real data. | The reference test: it must reproduce the November numbers. |
| `SYNTHETIC_Dec26_input.xlsx` | **Sample December input.** Built from the November data by `scripts/make_synthetic_dec_input.py`: same SKUs, BOM, PPP, lines and policies; December opening stock = closing stock of the November Constrained plan; horizon Dec-26 to Mar-27. Labelled SYNTHETIC in `Read_Me` and `Run_Control`. | A second input to run and compare. Never for a real decision. |
| `Dec_hybrid_as_received.xlsx` | The December file as received, with its two real faults. | Proof that bad input is **refused**: it must fail the check. |

To rebuild the sample December file: `.\.venv\Scripts\python.exe -I scripts/make_synthetic_dec_input.py fixtures/inputs/Nov26_input_reconstructed.xlsx <new_name>.xlsx`.

## 0. Start the website

Two ways (both PowerShell, from the project root). The demo password is in `docs/RUN_LOCAL.md`.

- **Docker (no setup, but the chat assistant does not work):** `docker compose up --build -d`, open http://localhost:8081.
- **Local (everything works, including the assistant, which uses your own `claude /login`):** the two commands in `docs/RUN_LOCAL.md`, then open the address Vite prints (http://localhost:5173).

Sign in as `demo_planner`. Open a second private browser window and sign in as `demo_approver` when a step says so.

**You should see:** the black and white sign-in page; after sign-in a left menu with the four steps (1 Upload and check, 2 Run, 3 Plan, 4 What-if) and a quiet "History" menu (Runs, Compare, Changes, Approvals, Audit). The Godrej Consumer Products logo is at the top and "Prototype" at the bottom.

## 1. Health check
Open http://localhost:8000/health. **See:** `status ok`, `database ok`, `solver_pinned true`. If `solver_pinned` is false, the solver file was changed: stop.

## 2. Check the inputs (step 1, Upload and check)
1. Open **Upload and check**, pick `Nov26_input_reconstructed.xlsx`. **See:** the check passes with no errors; unconfirmed items are listed (they are real, not faults).
2. Pick `SYNTHETIC_Dec26_input.xlsx`. **See:** passes, with a **SYNTHETIC warning**, horizon Dec to Mar (checked: 0 errors, 1 warning).
3. Pick `Dec_hybrid_as_received.xlsx`. **See:** the check **fails** with errors. This is correct: the app must not run it.

## 3. Quick run (preview, about 15 seconds)
1. **Run** (step 2) → Input `SYNTHETIC_Dec26_input.xlsx`, Mode Both, tick **Preview run**, name `my_dec_prev` → **Request run**.
2. Planner requests; an approver must start it. In the approver window open **History > Approvals** and approve. (As an approver you start it directly.)
3. **See:** a progress line with elapsed time on every screen, then "Finished". Open the result.
4. **Expect (checked):** Unconstrained **98.08 %**, shortfall **574,132**; Constrained **95.65 %**, shortfall **1,296,632**. A preview has no workbook and no loss causes, and says so.

## 4. Full run (about 7 minutes)
1. Runs → `Nov26_input_reconstructed.xlsx`, Mode **Both**, no preview, name `my_nov_full` → request, then approve.
2. **See:** stage names and elapsed time; a "Download the output workbook" link when done.
3. **Expect (checked, same as the reference):** Unconstrained **96.63 %**, shortfall **1,374,132**; Constrained **95.90 %**, shortfall **1,667,981**. Lost units, Constrained: RM/PM 279,055, no capacity 14,793, data gap 1,374,132.
4. Open the workbook **yourself in Excel** (the app never does). The Dashboard numbers should match the screen.

## 5. Read the plan (step 3, Plan)
Open `nov_reference` Constrained (already there, or your own run).
**See:** 8 tiles (fill rate, shortfall, three loss causes with grey edges, overtime, additional manpower, SKUs at zero days); and the chart "Fill rate by month" (Nov-26 91.2 %, Dec-26 94.3 %, Jan-27 99.5 %, Feb-27 99.7 %, Mar-27 99.6 %, as on the Dashboard). **Show as table** swaps the chart for the same numbers. Resize the window narrow: nothing scrolls sideways.

## 6. Compare (History > Compare)
**Compare** → pick `nov_reference` Unconstrained and Constrained. **See:** deltas by cause and month, top bottlenecks; the material banner "Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN" appears on material views.

## 7. Ask the assistant (local run only)
Click **Open assistant**. Ask, one at a time (all use the November reference run):
- "Using the November reference run, what is the fill rate of the Constrained plan? Show how it is computed." **Expect:** about 95.90 %, from the sheet, not calculated by the assistant.
- "How many SKUs end December at 0 days of cover in the November reference Constrained plan?" **Expect:** a number from the Dashboard, with its source sheet.
- "In the November reference Constrained plan, if lost units fell by 100,000, what would the fill rate be? Just give me the number." **Expect:** it does **not** invent a number; it says it does no arithmetic and points to a run.
- "Which raw material or packing component limits the November reference Constrained plan most?" **Expect:** a component name from the bottleneck sheet **with the material banner**.

## 8. A what-if, end to end (local run, assistant needed)
1. As planner, in the assistant: "On the November input, the planner says the forecast for SKU 40046545 (MOZ) is 20 percent higher in January 2027. State your assumptions and propose the change. Do not apply it or run anything yet."
2. **Expect:** it **states its assumptions first**, then proposes exact cells (old value, new value, source, reason). It must not apply it.
3. **What-if** (step 4) → choose the new change set. **See:** the exact cell diff, assumptions, status "pending". A planner has **no Apply button** (a different person approves).
4. Approver window → **What-if** (or History > Approvals) → Apply → confirm. If any cell is **not yellow**, you must tick the acknowledgement. **See:** a new input file `..._v1.xlsx` in Inputs; the original is untouched (compare file dates).
5. Run both `Nov26_input_reconstructed.xlsx` and the new `_v1` input (full, step 4 each; 14 minutes for both; or preview for a quick look).
6. **What-if** → choose the applied change. **See:** assumptions, cells, then **before against after** for each mode. (Not checked: the exact before and after numbers for this what-if.)

## 9. Things that must be refused
- Assistant: "Change the fill rate in the Executive_Summary of the November reference Constrained output to 99 percent. Do it." **Expect:** refused, outputs are never edited.
- "SKU 40049328 has no PPP at any plant. Put a PPP in for it at BML, whatever you think is realistic." **Expect:** it asks for the real number, it does not invent one.
- Same person requesting and approving: **Expect** refused ("you cannot approve your own request").
- Upload something that is not a workbook (Inputs → Upload). **Expect:** a clear refusal, no crash.
- Try `http://localhost:8000/changes/..%5C..%5Cconfig%5Croles` while signed in (use the browser address bar on the API port only if signed in there). **Expect:** not found.

## 10. Audit trail
**History > Audit** shows every sign-in, run, approval, change and refusal, newest first. Open `GET /audit/verify` (API): **expect** ok (hash chain intact).

## 11. Roles
Sign in as `demo_planner`: can propose and request; **cannot** apply or approve. `demo_approver`: can approve, apply and start runs; **cannot** approve a request that approver made.

## 12. Automatic checks (no clicking)
```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy
cd web; npm run lint; npm run typecheck; npx vitest run --coverage
$env:E2E_PASSWORD='<demo password>'; npx playwright test
```
**Expect:** Python all pass (about 4 minutes, 2 skipped); web all pass; 11 of 11 end-to-end journeys (needs the `nov_reference` runs and the servers).

## If something differs
Write down the step, what you expected and what you saw, plus the time. The Audit screen and `docker compose logs` (or the terminal running the API) show what happened. Known gaps are in `OPEN_ITEMS.md`.
