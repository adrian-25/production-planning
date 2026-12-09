# Phase 3 report: web app with assistant sidebar and role-based permissions

Stack as agreed in `docs/PHASE3_STACK.md` (decisions 8 to 12 in `docs/DECISIONS.md`). How to run: `docs/RUN_LOCAL.md`.

## What was built

| Part | Where | Notes |
|---|---|---|
| API | `api/app/` | FastAPI; layers `schemas / services / routers / core`; SQLAlchemy 2 + Alembic (one migration, `alembic upgrade head` runs at start); SQLite locally, Postgres by changing `MOZ_DB_URL`. |
| Worker | `worker/main.py`, `api/app/worker_loop.py` | Queue in the DB; atomic claim; a job left "running" by a dead worker is marked failed, never silently re-run. `MOZ_INLINE_WORKER=1` runs it inside the API for local use. |
| Auth | `api/app/core/security.py`, `services/auth.py` | scrypt passwords, random session token stored hashed, httpOnly + SameSite=Strict cookie, `X-Requested-With` header on every non-GET, login rate limit (5 per 15 min), same error for unknown user and wrong password. |
| Roles | `config/roles.json`, `config/policy.json` | viewer, planner, approver (assumed, not yet confirmed). A requester can never approve their own request (policy flag exists, default off). |
| Approvals | `services/approvals.py` | Planner run requests and assistant requests wait for a different approver; expire after 15 minutes. |
| Assistant | `services/assistant.py`, `routers/assistant.py` | One task per chat owns the Claude client; SSE events `text, tool, approval_requested, approval_decided, done, error, end`; a user cannot reach another user's chat; max 3 per user; idle chats closed. |
| Web | `web/` | React 18, TypeScript strict, Vite. Screens: sign in, Inputs, Runs, Run detail, Compare, Changes, Approvals, Audit, Assistant sidebar. A local `src/ui` adapter replaces the Godrej shared-ui package (not reachable from here). |
| Tool-layer changes | `moz_planner/` | Self-approval ban in `apply_changes`; audit log lock (API and worker both write); web approval mode in the agent gate. The solver is untouched and still hash-pinned. |

## Verified

- Python tests: **109 passed, 2 skipped** (the slow full-run ones). The new API tests cover sign-in, cookies, CSRF, rate limit, role gating, the requester != approver rule, uploads (wrong type, corrupt, not an input workbook), path safety, jobs, the worker loop, approvals, and the assistant service with a fake model. API coverage about 91 % (gate 90 %).
- Web, re-run by me: `npm run lint` clean, `npm run typecheck` clean, `npm test -- --coverage` 243 passed (statements 99.3 %, branches 94.6 %, functions 99.4 %, lines 99.7 %), `npm run build` OK. Three tests timed out intermittently under load at the default 5 s; I raised the test timeout to 20 s and it then passed twice in a row.
- **Real browser run** (API + Vite dev server, Chrome-based pane, real data):
  - Sign in as the planner, then as the approver; Inputs list with the SYNTHETIC badge and the check results (0 errors, 1 warning, 4 notes) match the terminal demo.
  - Run detail for the November Constrained reference shows fill 95.90 %, demand 40,722,648, shortfall 1,667,981, lost by cause and by month, matching the reference workbook.
  - **Two-person approval**: the planner requested a preview run and saw "Waiting for approval"; the approver saw it in Approvals (with a count badge), approved it in a confirm dialog; the worker ran the real solver (11 s) and the job showed requested by planner, approved by approver, finished.
  - **Assistant in the browser with a real model** (Sonnet through the developer's Claude login): tool chips streamed, the answer matched the terminal demo's input check. No approval was needed for that question.
  - Audit screen lists events; a real preview job via the API also ran earlier (19.9 s, fill 95.90).
- Servers started for these checks were stopped afterwards.

## Not verified

- The assistant's approval card with a live model (planner asks for a run, a second browser's approver approves). Covered by tests with a fake model, not driven live.
- Compare, Changes and Upload screens in the real browser (covered by web unit tests and API tests).
- Responsive layout at 320 / 375 / 768 px and a full accessibility audit (only lint rules and focus handling in dialogs).
- The real Gi Sans fonts (Arial fallback rendered).
- Swapping in the real shared-ui package; Cypress (not installed; stated in `web/README.md`).
- Deployment anything: no Terraform, no containers, no Azure resources, by decision.
- Workbooks opened in Excel.
- One API test (assistant approval gate) failed once in a full run and passed 5 times after; the cause was not found. Its failure message now prints the events if it recurs.

## Findings and open items

1. **A single approver cannot approve their own proposal.** With one approver, Punyadeep's own change proposals need Valter (planner) to propose them, or `allow_self_approval` in `config/policy.json` set to true. Your call.
2. **Server file paths are sent to the browser** (`input`, `path` fields hold absolute server paths). The UI shows only file names, but the API should return project-relative paths before real users.
3. **Audit log is still a hash-chained file**, not a database table; fine for one machine, to be moved before a multi-instance deployment.
4. `Concern_Center` still cannot be read as a ranked list (tool gap from Phase 2).
5. Credentials: the assistant needs a real key or Azure Claude endpoint before shared use; the subscription login is for development only (`MOZ_ASSISTANT_USE_LOGIN=1`).
6. Small API gaps noted by the front-end build: `/compare` returns 200 with an `error` field on a plan-mode mismatch; table sheets are capped at 500 rows with no offset; the runs list has no plan-mode field.
7. Roles and the editable-cell allowlist still need confirmation by Valter. The golden-answer wording (Phase 2 finding) is still open.
8. Python is 3.13 here; the GCPL standard is 3.12.

## Next step

Phase 4: the evaluation set on Sonnet, then Opus, reporting quality, cost and time per run (the golden Q&A, the perturbation and regression tests, and the guardrail tests, scored against sheet-verified facts).
