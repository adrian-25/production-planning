# Runbook (prototype, laptop or Docker)

For someone with no context. Local only; there is no deployed environment yet. Commands are PowerShell from the project root.

## 1. Is it up?
1. `curl http://localhost:8000/health` should return `{"status":"ok",...,"database":"ok","solver_pinned":true}`.
2. `solver_pinned: false` means the solver file was changed. **Stop.** Restore `solver/moz_rsa_solver_lines.py` from the original (hash in `solver/SHA256SUMS`); never edit it.
3. HTTP 503 with `database` not ok: the database file is missing or locked (step 5).
4. Docker: `docker compose ps` shows `api` healthy, `worker` and `web` up.

## 2. Where things are
- Logs: terminal of `uvicorn`, or `docker compose logs api worker web --tail 100`. Each response has an `X-Request-ID`; the same id is in the access log.
- Data: `runs/` (`app.db`, `inputs/`, `outputs/<run>/`, `changesets/`, `audit.jsonl`). In Docker it is the volume `moz-rsa_runs`.
- Audit log check: the hash chain is checked by `GET /audit/verify` (needs the read_audit permission) and `moz_planner.audit.verify()`. Never edit `audit.jsonl` by hand.

## 3. Restart
- Local: stop `uvicorn` and `npm run dev`, start them again (`docs/RUN_LOCAL.md`).
- Docker: `docker compose restart api worker web`. A solver job in progress is lost; queue it again from the Runs screen.

## 4. Roll back
There is no deployment yet. Roll back code with git (`git log`, then check out the previous commit) and re-run the tests. Data never needs a rollback: inputs are versioned copies and outputs are never edited.

## 5. Common failures
| Symptom | Cause and action |
| --- | --- |
| Sign-in page says "Sign-in failed" for a right password | Too many attempts: wait. Or `APP_ENV=local` is missing, so demo users were not created: restart with it. |
| API refuses to start: "only run with APP_ENV=local" | You set `MOZ_DEMO_LOGIN` or `MOZ_SEED_DEV_USERS` without `APP_ENV=local`. This is deliberate. |
| Run stays "queued" | No worker. Start `python worker/main.py`, or set `MOZ_INLINE_WORKER=1`, or check `docker compose logs worker`. |
| Run is "failed", message mentions the solver hash | See 1.2. |
| A full run takes 7 minutes or longer | Normal (about 7 minutes both plans; 20 minutes under heavy machine load). A preview takes about 15 seconds and has no cause buckets. |
| Web shows an empty page with the API down | `npm run dev` proxies `/api` to port 8000; start the API. |
| Docker: "port is already allocated" | Another program uses the port. Set `$env:WEB_PORT='9090'`; for 8000 stop the other API. |
| Chat assistant does not answer in Docker | No model credentials in the container (`docs/DOCKER.md`). |
| Upload rejected | Over `MOZ_MAX_UPLOAD_MB` (50), or not an xlsx workbook. |

## 6. Who to ask
No owner is named yet (`OPEN_ITEMS.md` 5e). Until then, the person who started the project. Put names here when they exist: business owner, technical owner, support contact.
