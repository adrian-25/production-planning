# Changelog

All notable changes. Newest first. Format: Keep a Changelog. Nothing here has been released or tagged yet.

## [Unreleased] - 4 Dec 2026
### Added
- Guided flow: 1 Upload and check, 2 Run, 3 Plan (with the assistant sidebar), 4 What-if with approval and before/after. Runs, Compare, Changes, Approvals and Audit moved under a quiet History menu. GCPL logo in the navigation and on the sign-in page.
- Two charts only: "Fill rate by month" (Plan) and its before/after twin (What-if), greyscale with a table view. The monthly fill rate is the Dashboard's own row; `compare_runs` carries it before and after.
- One Playwright test of the four-step flow (`web/e2e/flow.e2e.ts`).
- Run page: 8 plain-language lever tiles; "Lost units by cause" and "Lost units by month" charts with legend, tooltip and table view.
- Split sign-in (black brand panel and form); a page title per screen; 44 px touch targets on small screens.
- Playwright: 11 end-to-end journeys (`web/e2e`), 4 tagged `@smoke`.
- Docker: `docker-compose.yml`, `docker/Dockerfile.api`, `docker/Dockerfile.web`, `docs/DOCKER.md`.
- Handover set: `AGENTS.md`, `READINESS.md`, `docs/RUNBOOK.md`, `docs/adr/`, `docs/TRACEABILITY.md`.
- Agent contract (`contract.json`), tool-output sanitiser, repeat-call limit, per-run ids and a `tool_result` audit event.
- API: request ids, security headers, scrubbed errors, `/health` with version, database and solver state, paging on `/runs` and `/changes`.
- Run progress and elapsed time on the Runs screen and a status line on every screen; what-if result (assumptions, exact cells, before and after).

### Changed
- Accent colours are for status only: loss-cause tiles and tags are greyscale; the font stacks no longer fall back to Arial (the Gi Sans files still have to be supplied).
- What-if skill: the model is monthly, so day-level wording ("due the 10th, now the 15th") is mapped to a month and said out loud; units are read from `Material_Master`.
- The loss-by-cause and loss-by-month charts are no longer shown on the Plan page (the components remain).
- The material banner is enforced by code in chat. Displayed numbers equal the sheets (rounded to what is shown).
- Seeded and demo users start only with `APP_ENV=local`.

### Fixed
- **Security (code review):** a signed-in user could read any `.json` file (including dev passwords) through a backslash in a change-set id on Windows; change-set ids are now validated everywhere (`config.changeset_path`).
- Run names `.` and `..` and names differing only by case could write outside or over another run; names must now start with a letter or digit and are compared case-insensitively.
- Approvals are decided atomically (an approval racing the timeout or a second approver can no longer overwrite each other).
- The sanitiser now cleans dict keys (workbook headers) and error text, and trusts its advisory key only at the top level; the prompt says tool output is data.
- `build_input` can no longer overwrite an existing workbook; the terminal chat resets its repeat-call counter per question.
- Run page: duplicated "%" in the headline table, "None" shown for missing manpower/zero-cover values, tiny chart axes, bars longer than their track, `1 min 60 s`.
- Docker: `index.html` is not cached, `.env.*` files are never copied into the image; CI now fails (does not skip) when the e2e password is missing.
- A 500 error on uploading a non-workbook zip on Windows.
- Sonnet read the lost-units count from the Dashboard card instead of the Concern_Center sheet (prompt and skill rule added).

### Known gaps
See `READINESS.md` and `OPEN_ITEMS.md`.
