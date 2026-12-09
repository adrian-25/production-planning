# Run in Docker (local, stage 0)

```powershell
docker compose up --build -d
```

Open http://localhost:8081 (change with `$env:WEB_PORT='9090'` if the port is taken; 8080 is often used by other tools). API health: http://localhost:8000/health. Stop: `docker compose down` (add `-v` only to delete the data volume `moz-rsa_runs`).

What it starts: `api` (Python 3.12, non-root, FastAPI), `worker` (the solver worker, same image), `web` (nginx serving the React build and proxying `/api/` to the API, as Azure would). One named volume holds `runs/` (database, inputs, outputs, audit log). Ports bind to `127.0.0.1` only. `APP_ENV=local` and `MOZ_DEMO_LOGIN=1` create the public demo users (`demo_planner`, `demo_approver`; password in `docs/RUN_LOCAL.md`). Never use this compose file outside a laptop.

Checked on 4 Dec 2026: stack healthy; `/health` shows the solver hash pinned; a preview and a **full run through the worker container** reproduced Unconstrained 96.63 % / shortfall 1,374,132 and Constrained 95.90 % / 1,667,981.

Not included, on purpose:
- **The chat assistant** needs model credentials. The local app uses the developer's own `claude /login`, which does not exist in the container. Set `ANTHROPIC_API_KEY` in a private `.env` that is never committed, and unset `MOZ_ASSISTANT_USE_LOGIN`. Not tried.
- **Postgres.** The volume holds SQLite. Postgres needs a driver in `requirements.lock` and a run of both migrations (OPEN_ITEMS).
- **Existing local runs.** The volume starts empty. Copy a run in with `docker cp`, or run one from the Runs screen.
- Images are not pinned by digest and not pushed anywhere.
