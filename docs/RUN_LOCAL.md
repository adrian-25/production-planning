# Run the app locally (PowerShell, from the project root)

One-time:

    .\.venv\Scripts\python.exe -m pip install -r requirements.lock
    cd web; npm install; cd ..

Start the API. `APP_ENV=local` is required for the seeded and demo logins: without it the API refuses to start when `MOZ_SEED_DEV_USERS` or `MOZ_DEMO_LOGIN` is set. `MOZ_INLINE_WORKER=1` runs the solver worker inside the API (local use). `MOZ_SEED_DEV_USERS=1` creates the three dev users and, if missing, writes `config/dev_users.json` with random dev passwords (the file is git-ignored; read your passwords there). `MOZ_ASSISTANT_USE_LOGIN=1` makes the assistant use your own `claude /login` (clears any API key or custom endpoint set in your shell); leave it out when a real key is set in the environment.

    $env:APP_ENV='local'; $env:MOZ_SEED_DEV_USERS='1'; $env:MOZ_INLINE_WORKER='1'; $env:MOZ_ASSISTANT_USE_LOGIN='1'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir api --port 8000

Start the web app (proxies `/api` to the API):

    cd web; npm run dev

Open the address Vite prints. Users: `punyadeep` (approver), `valter` (planner), `guest` (viewer).

Separate worker instead of the inline one (as on Azure):

    .\.venv\Scripts\python.exe worker\main.py

Settings are environment variables (`api/app/core/settings.py`): `MOZ_DB_URL` (SQLite by default, Postgres later), `MOZ_SESSION_TTL_HOURS`, `MOZ_COOKIE_SECURE=1` behind HTTPS, `MOZ_CORS_ORIGINS`, `MOZ_ASSISTANT_MODEL`, `MOZ_MAX_UPLOAD_MB`.

Tests: `.\.venv\Scripts\python.exe -m pytest tests -q` (add `--runslow` for the full-solver tests).

Two people are needed to see the full approval flow: sign in as `valter` in one browser window and as `punyadeep` in a private window. A requester can never approve their own request (`config/policy.json`).

Demo logins: with `MOZ_DEMO_LOGIN=1` (set in `.claude/launch.json`) the API also creates `demo_planner` (planner) and `demo_approver` (approver), both with the public demo password `moz-demo-2026`, to show the two-person approval flow in two browser windows. Local use only: the API refuses to create them when `MOZ_COOKIE_SECURE=1`. Do not enable this on a shared or Azure deployment.

How long a run takes: a **full run takes about 6 to 7 minutes** (both plans; measured here with other jobs running). A **preview** takes about 15 seconds. While a job runs, the Runs screen shows its stage (for example "Unconstrained plan solved. Writing its workbook, then solving the Constrained plan") and how long it has been running, and a status line under every screen shows the same. The stage comes from the lines the solver itself prints (the solver is started with `-u`, unbuffered; the solver file is not changed). A toast tells you when the run finishes or fails.

Yellow cells: the approver sees each changed cell tagged Yellow, NOT yellow or "not marked". A change set with cells outside the planner's yellow cells can only be applied after the approver ticks an acknowledgement (in the approval card, or in the Apply dialog on the Changes screen). The tick is recorded in the audit log.

What-if result: open an applied change on the Changes screen. It lists the assumptions and the exact cells, then, for each plan mode that has been run on both the original input and the new version, the before and after. Run both inputs from the Runs screen first. Only full runs name the limiting material and its "units released if fixed alone".

Database migrations run at start-up (`alembic upgrade head`). Checks: `ruff check .`, `mypy`, `pytest` (90 % coverage gate), and in `web/`: `npm run lint`, `npm run typecheck`, `npx vitest run --coverage`.

End-to-end journeys (Playwright, real API and web app, nothing mocked): in `web/`, `$env:E2E_PASSWORD='<the demo password above>'; npx playwright test` runs 11 journeys in about 30 seconds; add `--grep @smoke` for the quick 4. They are read-only on the two November reference runs (`nov_reference`), so they need those runs to exist in `runs/`, which is why they are not in `ci.yml` yet. Uses the installed Chrome; the password is read from the environment, not from a file. Reports and traces of failures are in `web/e2e-results/`.
