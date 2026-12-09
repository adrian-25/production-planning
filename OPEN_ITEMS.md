# Open items

One list, kept current. "Owner" is who has to act. Status as of 4 Dec 2026.

## Needs a decision or a fact from a person

| # | Item | Owner | Why it matters |
|---|---|---|---|
| 1 | **The brief's golden sentence is wrong.** It says overtime is "fully used for 570,559 lost units" for SUPER N. LOOK COL (SKU 40046545). 570,559 is the **Dec-26 "data gap / not planned" total for all SKUs** (Dashboard K19). This SKU loses 0 in December and 114,984 in November (component 10010670, PP BOBBIN T-TYPE #39, short 8.7K). Yaki is 100 % utilised at BML, Nampula and Beira in Dec, but overtime on it is 0 at BML. The evals and the `why-sales-lost` skill use the sheet-based wording. | Punyadeep | Confirm the golden test may assert the sheet-based wording; correct the brief. |
| 2 | **Yellow cells.** The workbook marks planner-owned cells yellow (fill `FFFFF2CC`), but the what-ifs need a wider list (demand, opening stock, receipts, PPP, minimums are not yellow). Built: the wider allowlist stays, every changed cell is tagged Yellow / NOT yellow / not marked, and an approver must tick an acknowledgement for non-yellow cells. The reconstructed Nov fixture has no fills at all. | Punyadeep, Valter | Confirm this is the rule you want, or tell me to restrict edits to yellow cells only. |
| 3 | **Roles.** `config/roles.json` is an assumption. | Valter, Punyadeep | Who may propose, approve, run, export. |
| 4 | **December PSI.** Not available. The December input is synthetic, built from the November data, and is labelled SYNTHETIC everywhere. | Planner | Nothing real can be planned for December until it exists. `build_input` has never run on a real PSI. |
| 5b | **Viewers can export tables.** A viewer cannot propose, apply or run, but can call the two export tools (and `navigate_ui`), as documented in `PHASE3_ADDENDUM.md`. | Valter, Punyadeep | Decide whether viewers may export. If not, the exports move behind an `export` permission (small change). |
| 5c | **13 assistant tools, the brief lists seven kinds.** The extras are session state, navigate, two exports, propose and `query_input`. The tool descriptions are small (about 1,700 tokens), so the cost is clarity, not size. Merging the two exports and folding `query_input` into `query_output` is possible but changes the surface every skill and eval case uses, so it is left until the eval set has repeats to catch a regression. | Engineer | Do it with the next eval re-run. |
| 5d | **Long chats.** Context compaction is not configured or tested (only `max_turns=40`). | Engineer | Run a 30-turn chat; add a "start a new chat" prompt in the sidebar. |
| 5e | **No named owner** for the assistant and its tools (the agentic standard needs one in the README and the app register). `docs/AGENT.md` also lists what is not done against that standard: no alerts or Application Insights, no per-run timeout or message rate limit, no durable chat history, no agent evaluation in CI. | Punyadeep | Name an owner; decide which of those gaps matter before real users. |
| 5f | **Backend standard deviations** (`docs/TRACEABILITY.md`, end): no `/api/v1` prefix; scrypt and a database session token instead of argon2 and JWT; tests on SQLite only; no worker health port. The GitHub workflows `.github/workflows/ci.yml` and `codeql.yml` are written but have **never run** (the project is not in its own repository). Dependency advisories were not checked (no audit tool run). | Punyadeep | Decide the prefix and whether to move to argon2 when Entra SSO is built. |
| 5a | **Real business data in the repository.** `fixtures/` (about 3.5 MB) holds the reconstructed November input, the two reference outputs and the attached December hybrid input: real-looking forecasts, BOMs and stock. Nothing has been pushed. | Punyadeep | Agree the data classification **before any push to GitHub**; then keep only the synthetic December file in the repo and move the rest to a private store. |
| 5 | **Builder defect** (`To_Not_Constrain` dropped by the input builder). The builder is checked after each build, not edited. | Punyadeep | Edit approval for the builder. |

## Not built or not done

| # | Item | Notes |
|---|---|---|
| 6 | Company sign-in (Entra SSO) | Needs an app registration from IT. Local users only today. |
| 7 | GCPL shared-ui package | Returns 404 from this machine; screens use the local `web/src/ui` adapter. A deviation from the frontend standard, to be removed when registry access exists. |
| 8 | Azure (App Service, ACR, Key Vault, Postgres, Blob), Terraform, CI pipelines | Hosting decided (Azure); nothing created. The audit log and runs live in local folders until then; the audit log should move into the database. |
| 9 | Python 3.12 | Developed on 3.13.3 on Windows; GCPL standard is 3.12. Untested on Linux. |
| 10 | Model endpoint | Runs on a subscription login. No Azure model endpoint tested; cost figures in `evals/results` are notional. |
| 11 | `Concern_Center` sheet reader | Not read by the tools. |
| 12 | Multi-user load | Two people at once on one server was not tested (SQLite and a file audit log). |
| 13 | Fonts | The UI names Gi Sans Display SemiBold and Gi Sans Text; the font files are not bundled, so a machine without them shows Arial. Needs the licensed font files from Brand. |
| 14 | **Code review (step 7), found and NOT yet fixed.** (a) `summary.py` drops blank cells with `if x is not None`, so a blank (not 0) cell in a Dashboard row would shift later months left; the November references reproduce today, so the layout works, but it needs column-position reads. (b) Server absolute paths appear in job, approval and change-set responses (`input_path`, `output_path`). (c) `compare_runs._d` rounds half to even, Excel half away from zero; the headline shortfall delta is on unrounded values; `fill_pct` is recomputed, not read from the sheet. (d) The audit chain is unkeyed SHA-256: a full rewrite is undetectable; use an HMAC with a secret outside `runs/` and anchor the head hash. (e) Applying or rejecting a change set is a read-check-write with no lock (two approvers at once). (f) Login rate limit is per process and keyed on the proxy address behind nginx; run uvicorn with `--proxy-headers`. (g) Terminal-chat mode lets one person request and approve; `contract.json` flags `approver_differs_from_requester` and `one_shot_token` are checked for presence only; tokens never expire. (h) Banner is only triggered by top-level `banner`/`material_bottlenecks`; a run manifest's material block or a raw Dashboard read does not trip it. (i) `build_input` only refuses existing targets in the agent wrapper, not in the function. (j) Upload zip-bomb guard trusts declared sizes. (k) Chart tooltip is mouse-only (the table view and row labels cover keyboard users). (l) Cookie `Secure` defaults off. (m) No CSP header. | Valter, Punyadeep | Decide order. (a), (c), (e) and (g) touch numbers or approvals, so they need tests first. |

## Known limits

- Reference audit event: one `apply` on 3 Dec shows `punyadeep` as requester and approver (Phase 2 demo, before the two-person rule). The audit chain forbids editing it; the rule now blocks it (tested).
- The audit log stores key, old value, new value and reason per cell since this change; older events do not.
- A full run is about 6 to 7 minutes. The brief's "about 80 s" was not reproduced.
- Preview runs have no cause buckets and name no components; the what-if result view says so and asks for a full run.
- Live-model behaviour varies run to run; the eval history has one run per case per model for the older runs.

Full detail of what was verified and what was not is in `AUDIT.md`.
