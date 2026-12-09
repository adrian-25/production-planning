# Traceability: rule, code, test

Each business or safety rule, where it is implemented, and the test that covers it. Update the row and the test together when a rule changes. Rules not implemented are listed at the end, with the reason.

| Rule (source) | Code | Test |
|---|---|---|
| The solver is never changed; a run is refused if its hash differs (brief) | `moz_planner/config.py solver_pinned_ok`, `tools/run_solver.py` | `test_cov_run_solver.py`; `cmp` against the original (AUDIT.md S1) |
| Official run command `python3 -I <solver> <input> <name>.xlsx --mode=` (brief) | `tools/run_solver.py` | `test_cov_run_solver.py`, `test_regression_perturbation.py` (preview), `--runslow` full runs |
| A no-change run reproduces the November reference | `tools/run_solver.py`, `summary.py` | `test_regression_perturbation.py`; full run checked by hand (AUDIT.md, Part B step 1) |
| Outputs are never edited | `tools/apply_changes.py` (refuses output workbooks), no write path to outputs | `test_agent_gate.py::test_cannot_edit_an_output_workbook` |
| Only planner-owned cells change, on a new versioned copy | `config/editable_cells.json`, `tools/apply_changes.py` | `test_apply_changes.py`, `test_cov_apply_changes.py` |
| Non-yellow cells are flagged and need the approver's acknowledgement | `apply_changes._check_change`, `services/approvals.py` | `test_apply_changes.py` (yellow tests), `test_api_runs_approvals.py` (acknowledgement tests), `ApprovalCard.test.tsx` |
| Never invent a value | `apply_changes._check_change` (needs source and reason) | `test_agent_gate.py::test_cannot_invent_a_value` |
| Assumptions stated before numbers move; stored; copied to `Run_Control` with `Confirmed = N` | `tools_sdk.t_propose`, `session.announce_assumptions`, `apply_changes` | `test_agent_gate.py` (assumption tests) |
| Changes need approval from a different person | `config/policy.json`, `services/approvals.py`, `session.consume_token` | `test_agent_gate.py`, `test_api_runs_approvals.py`, `test_api_auth_roles.py` |
| Every step is in a tamper-evident audit log | `moz_planner/audit.py` | `test_cov_misc.py` (lock, chain), `test_cli.py`, AUDIT.md S-rows |
| Material views carry the mandatory banner, enforced by code in chat | `tools/query_output.py`, `session.finish_turn`, `MaterialBanner.tsx` | `test_banner_enforced.py`, `WhatIfResult.test.tsx`, `test_ui_and_export.py` |
| Months are read from workbook headers, never hard-coded | `summary.py`, `tools/inspect_input.py` | AUDIT.md S4 (grep); `test_validate_inspect.py` |
| Numbers shown equal the sheets (rounding) | `summary.py`, `tools/compare_runs.py _d` | `test_changes_result.py` (rounding tests) |
| Tool output is untrusted; instruction-like text removed | `agent/sanitize.py`, `tools_sdk.wrap` | `test_agent_contract.py` |
| Roles limit what a user can do | `config/roles.json`, `core/security.require` | `test_api_auth_roles.py` |
| Login rate limit, generic auth errors, httpOnly SameSite cookie, CSRF header | `services/auth.py`, `core/security.py` | `test_api_auth_roles.py` |
| Seeded and demo users only with `APP_ENV=local` | `main.lifespan` | `test_api_standard.py::test_seeded_and_demo_users_refuse_to_start_outside_local` |
| No server paths or secrets in errors | `core/scrub.py`, `core/errors.py` | `test_api_standard.py` |
| The web client only calls endpoints that exist | `web/src/api/endpoints.ts` vs OpenAPI | `test_api_standard.py::test_every_endpoint_the_web_client_calls_is_in_the_openapi_description` |
| The reference runs show 95.90 % / 1,667,981 (Constrained) and 96.63 % / 1,374,132 (Unconstrained) in the website | `summary.py`, `KpiStrip.tsx` | `web/e2e/journeys.e2e.ts` (Playwright, needs the `nov_reference` runs) |
| Loss charts equal the tiles and the table view | `LossBars.tsx`, `lib/kpis.ts` | `LossCharts.test.tsx`, `web/e2e/journeys.e2e.ts` |

## Deliberately not implemented

- **`/api/v1` prefix.** The standard puts it in `main.py`. The web app, the Vite proxy and the tests call unprefixed paths; changing them is churn with no behaviour gain until a second client exists. Decide with the Azure routing.
- **argon2 and JWT.** Passwords use stdlib scrypt; sessions are random tokens stored hashed in the database, in an httpOnly cookie. This is revocable server-side (a JWT is not). The standard names argon2 and a signed JWT; swapping is possible when the Azure app is built (Entra SSO replaces both).
- **Postgres in tests.** Tests run on SQLite; the models avoid Postgres-only types, but Postgres was never run (OPEN_ITEMS.md).
- **Worker `/health`.** The worker is a separate process with no HTTP port; the API reports its own health only.
