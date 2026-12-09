# MOZ/RSA Planning Assistant

A website and chat assistant for the MOZ/RSA planners. It sits on top of the existing solver and never changes it.

```
input workbook  ->  check  ->  solver  ->  plan (workbooks, dashboard)  ->  questions and what-ifs in chat
```

A what-if edits a **new versioned copy** of the input (never the original), re-runs the solver, and shows before against after. The assistant does no arithmetic: every number comes from a solver output sheet or a deterministic tool. Every change needs a different person to approve it, and every step is written to a tamper-evident audit log.

**Status: prototype (stage 0).** Runs on a laptop with local users. No SSO, no Azure resources, no real December PSI. See `OPEN_ITEMS.md` for what is not done and `AUDIT.md` for what was checked and what was not.

## The rules it keeps

- The solver `solver/moz_rsa_solver_lines.py` (v2.2) is **hash-pinned** (`solver/SHA256SUMS`). A run is refused if the file differs. Official command: `python3 -I moz_rsa_solver_lines.py <input> <name>.xlsx [--mode=...]`.
- Output workbooks are never edited. All changes go to a new input version, then a re-run.
- Only planner-owned cells can be changed (`config/editable_cells.json`). A cell that is **not** one of the workbook's yellow cells is shown as such, and the approver must tick an acknowledgement before it can be applied.
- Assumptions are stated before numbers move, stored with the change set, and copied to `Run_Control` with `Confirmed = N`.
- Material views carry the banner "Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN".
- Months are read from the workbook headers, never hard-coded.
- Nothing is invented: a missing forecast, PPP, BOM, stock, line rate, overtime or cover-band value is asked for, not guessed.

## Layout

| Folder | What is in it |
|---|---|
| `solver/` | The unmodified solver and its checksum file. |
| `moz_planner/` | The tool layer (inspect, validate, query, apply changes, run solver, compare, export), the agent session and the audit log. The only code that touches workbooks. |
| `api/` | FastAPI app: sign-in, runs, jobs (DB queue), compare, change sets, approvals, audit, assistant (SSE). Alembic migrations in `api/alembic`. |
| `worker/` | Solver worker (separate process; the API can also run it inline for local use). |
| `web/` | React 18 + TypeScript (strict) + Vite. Screens use a local `src/ui` adapter in place of the GCPL shared-ui package (not reachable from here). |
| `config/` | `roles.json`, `policy.json`, `editable_cells.json`. |
| `fixtures/` | Reference workbooks (Nov-26) and test inputs. The December input is **SYNTHETIC**. |
| `evals/` | 18 recorded eval cases, scorers, and `results/history.csv` (one row per case per run). |
| `tests/`, `web/src/**/*.test.*` | Python and web tests. |
| `docs/` | Decisions, phase reports, `RUN_LOCAL.md` (runbook). |
| `.claude/skills/` | The planner-facing skills the assistant loads (input check, what-ifs, why-sales-lost, read-the-dashboard, compare). |

## Run it

Full steps and settings are in `docs/RUN_LOCAL.md`. In short (PowerShell, project root):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
cd web; npm install; cd ..
```

```powershell
$env:APP_ENV='local'; $env:MOZ_SEED_DEV_USERS='1'; $env:MOZ_DEMO_LOGIN='1'; $env:MOZ_INLINE_WORKER='1'; $env:MOZ_ASSISTANT_USE_LOGIN='1'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir api --port 8000
```

```powershell
cd web; npm run dev
```

Open the address Vite prints. Local demo logins `demo_planner` and `demo_approver` use the public demo password in `docs/RUN_LOCAL.md` (local use only).

Docker alternative: `docker compose up --build -d`, then http://localhost:8081 (`docs/DOCKER.md`). Readiness against the GCPL standard: `READINESS.md`.

A **full run takes about 6 to 7 minutes** (both plans, measured on this machine). The Runs screen and a status line on every screen show the stage and elapsed time. A **preview** takes about 15 seconds and has no workbook and no cause buckets; confirm with a full run before quoting causes.

## Check it

```powershell
.\.venv\Scripts\python.exe -m pytest -q            # Python tests, with the 90 % coverage gate (about 10 min; --runslow adds the real-solver tests)
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy
cd web; npm run lint; npm run typecheck; npx vitest run --coverage
```

The live-model evals (cost money on a model run; use the subscription login):

```powershell
$env:PYTHONPATH='.'; .\.venv\Scripts\python.exe -X utf8 -m evals.harness --model sonnet --login
```

## Roles (assumed, not confirmed)

`punyadeep` approver, `valter` planner, `guest` viewer, plus `demo_planner` / `demo_approver`. A requester can never approve their own request (`config/policy.json`). Unknown users are viewers.
