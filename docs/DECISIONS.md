# Decisions and assumptions (MOZ/RSA Planning Assistant)

Status key: **D** = decided by Punyadeep, **A** = assumed by the engineer (needs confirmation), **O** = open.

| # | Item | Status | Note |
|---|---|---|---|
| 1 | Hosting | **D** | Azure. Default shape from the GCPL Azure standard (App Service container, ACR, Key Vault, Blob, Log Analytics) applies when Phase 3 starts. No Terraform is written before that; every deviation from the default shape (for example a worker for 5-minute solver runs) becomes an ADR first. |
| 2 | Roles | **O** | Not answered. **A** for now: `viewer` (read), `planner` (read + propose changes), `approver` (approve + run). Configured in `config/roles.json`; nobody gets approver rights by default except the named owner. |
| 3 | December PSI | **D** | Not available. A **synthetic** December input is generated from the November data (`scripts/make_synthetic_dec_input.py`). It is labelled SYNTHETIC in Read_Me and Run_Control and must never be used for a real planning decision. |
| 4 | Framework | **D** | "Any will do". **A**: Claude Agent SDK (Python). Tools are plain Python functions with no framework import, so the choice can be changed in Phase 2 at low cost. Open risk: running it on Azure needs a Claude endpoint reachable from Azure; to be verified at the start of Phase 2. |
| 5 | Section-14 items blocking the demo | **D** (engineer's call) | (a) Dec opening FG/RM: the synthetic input uses the November Constrained plan's closing stock. (b) Editable cells: explicit allowlist in `config/editable_cells.json` (yellow cells alone do not cover the planned what-ifs). (c) A summary-only preview run (LP without writing workbooks, about 15 s) is added; full workbooks are produced only on approval. The solver source is not modified. |
| 6 | Builder defect (`To_Not_Constrain` dropped) | **O** | `build_input` verifies carry-forward after a build and fails loudly if the marker count drops. The builder itself is not edited without approval. |
| 7 | The attached "Dec" hybrid input | **A** | Kept as `fixtures/inputs/Dec_hybrid_as_received.xlsx`, used only as a failing-validation fixture (text BOM codes, stray backtick). Not edited. |
| 8 | Phase 3 assistant runtime | **D** | Keep the Claude Agent SDK behind an `AgentRuntime` protocol; revisit after Phase 4 measures cost and speed. |
| 9 | Phase 3 sign-in | **D** | Seeded local users for the prototype; company Entra SSO later (needs an IT app registration). |
| 10 | Phase 3 UI package | **D** | `@godrej-consumer-products-gcpl/shared-ui` returns 404 from this machine. Screens import from one local `ui` adapter module (plain React) and swap to shared-ui when registry access exists. Deviation from the GCPL frontend standard, to be removed. |
| 11 | Phase 3 layout | **D** | One folder (`api/ web/ worker/ solver/`), split into GCPL repos later. Details: `docs/PHASE3_STACK.md`. |
| 12 | Phase 3 approvals | **A** | Requester and approver must be different people (GCPL agentic standard); Phase 2 allowed self-approval. Roles table in `docs/PHASE3_STACK.md` still to be confirmed. |

Rules carried from the instructions: say what is assumed before numbers move; never fabricate; all changes through the input workbook and a re-run; never edit outputs; every new assumption is a `Run_Control` row with `Confirmed = N`.
