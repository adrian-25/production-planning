# Readiness: moz-rsa-planning-assistant

**PROTOTYPE (stage 0).** Checked 4 Dec 2026. Commit `9fc34169` plus uncommitted work (nothing from steps 1 to 6 is committed yet).
Shape note: this is one folder (monorepo), not the three-repository shape (`-backend`, `-frontend`, `-infra`) the standard assumes. Items that need three repositories are marked accordingly.

**Recommended stage: 0 Prototype.** It runs on a laptop and in Docker with local users and Nov-26 reference or synthetic data only.
**Blocks Dev (stage 1):** no Azure sign-in (Entra SSO), the shared UI package is a local stand-in, no GitHub repository or pipeline run, no Azure infrastructure, Postgres never run, no named owner.

| Area | Item | Result | Evidence | Fix (skill) |
| --- | --- | --- | --- | --- |
| A | Three repositories | **fail** | One folder; `api/`, `web/`, `worker/` side by side | app-delivery (split, see `gcpl-tech-monorepo-to-multirepo-split`) |
| A | `DEV`, `UAT`, `main` branches | **fail** | Only `clean-slate` and `master` exist | app-delivery |
| A | `ci.yml` and `codeql.yml` | **gap** | Written to the standard order; **never run** on GitHub. No `deploy-app.yml`, `deploy-infra.yml` | app-delivery |
| A | Branch protection, Environments | not verified | Not on GitHub | app-delivery |
| B | No secret, token or key in code | **pass (searched)** | Searched the tree (not `.venv`, `runs`, `node_modules`) for `sk-ant-`, AWS key, private key, `ghp_` patterns: none. The public local demo password appears in `docs/RUN_LOCAL.md`, `api/app/services/auth.py`, `tests/test_cov_api.py` by decision (local only). `git log` not searched | azure-infra |
| B | Config from environment | pass | `api/app/core/settings.py`; compose passes env | backend |
| B | Key Vault, managed identity, OIDC | **fail** | No Azure resources exist | azure-infra |
| B | Containers non-root, pinned base | **gap** | API runs as uid 10001 (checked in the running container); base tags are `python:3.12-slim`, `node:22-alpine`, `nginx-unprivileged:1.27-alpine`, **not pinned by digest** | azure-infra |
| B | Local-only features off outside local | pass | Seeded and demo users refuse to start unless `APP_ENV=local` (`test_api_standard.py`) | backend |
| B | Entra SSO | **fail** | Local accounts only | azure-infra |
| B | Lock files and vulnerability scan | **gap** | `requirements.lock`, `package-lock.json` committed. `npm audit --omit=dev`: 0 vulnerabilities. **No Python scan run** (`pip-audit` not installed); CodeQL never run | backend |
| B | Model never computes figures | pass | Tool layer, contract and `test_agent_contract.py`; evals 17/18 (Sonnet), 18/18 (Opus) before the latest changes | mcp-agentic |
| C | `GET /health` without login, container health check | pass | Live: `{"status":"ok","version":"0.1.0","database":"ok","solver_pinned":true}`; API container reports healthy | backend |
| C | Tests and 90 % gate | pass | Python: 397 passed, 2 skipped, gate met (last printed figure 98.74 %). Web: 289 passed, coverage 99.13 / 93.65 / 99.45 / 99.68. Playwright: 11 of 11 | testing |
| C | Lint and type check | pass | `ruff` and `mypy` clean (last run after step 3, no Python changed since); ESLint and `tsc` clean after step 5 | backend, frontend |
| C | Migrations on an empty database | pass on SQLite | Alembic 0001, 0002 applied at start in the Docker container. **Postgres never run** | backend |
| C | Shared UI package only | **fail** | `src/ui` local adapter; the package cannot be installed here | frontend, shared-package |
| C | Structured logs, standard errors | pass | Request id, scrubbed errors, access log without query (`test_api_standard.py`) | backend |
| C | One image for every environment | **gap** | Images built once and run in Docker; config by environment. Not promoted by SHA (no registry) | app-delivery |
| C | Runs in Docker, same results | **pass** | Python 3.12.16, non-root. A **full run** inside the containers reproduced Unconstrained 96.63 % / 1,374,132 and Constrained 95.90 % / 1,667,981. Solver hash in the container `ca026391...` | prototype |
| D | README with PROTOTYPE banner | pass | `README.md` (status line) | prototype |
| D | `AGENTS.md`, runbook, ADRs, changelog | pass (new) | Written in this step; the runbook commands were run once, not by someone new to the project | prototype |
| D | Named owners | **fail** | No business, technical or support owner named (`OPEN_ITEMS.md` 5e) | app-delivery |
| D | Known gaps written down | pass | `OPEN_ITEMS.md`, `AUDIT.md`, this file | prototype |
| E | Shared package from GitHub Packages | **fail** | Not used (stage 0 only) | shared-package |
| E | Version tags, release notes, SHA-tagged images | **fail** | No tags; `0.1.0` in `pyproject.toml` and `/health` | app-delivery |

**Numbers:** backend 397 tests passed (2 skipped need `--runslow`), coverage gate met; frontend 289 passed, 99.13 % statements; end-to-end 11 of 11; lint clean.

**Not verified:**
- GitHub CI and CodeQL (never run); Python dependency advisories.
- Postgres; Azure; Entra SSO.
- The chat assistant inside Docker: it needs model credentials the stack does not have (`docs/DOCKER.md`).
- Excel opening the output workbooks (only the user opens them).
- Real December PSI; real devices; a screen reader.
- A new person following `docs/RUNBOOK.md` cold.

**Next step:** name an owner, decide the open items in `OPEN_ITEMS.md`, split into the three repositories, and ask the technical team for the day-0 tickets (`gcpl-tech-app-delivery`). The readiness check is a floor, not a sign-off; the design review gate is signed by people.
