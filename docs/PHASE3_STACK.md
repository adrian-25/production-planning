# Phase 3 stack proposal (to agree before any code)

Goal: a web app where a planner checks an input, runs the solver, reads the output, asks the assistant questions, and applies and compares what-ifs, with role-based permissions. The solver stays unmodified and pinned. The model never edits outputs and never does arithmetic.

Follows the GCPL standards for backend (FastAPI), frontend (React + shared-ui) and agentic apps. Hosting is Azure (decided earlier); **no Terraform and no deployment in Phase 3**.

## Proposed stack

| Layer | Choice | Why |
|---|---|---|
| API | FastAPI, Python 3.12, SQLAlchemy 2, Alembic, pydantic; layers `schemas / services / routers / core` | GCPL default. The Phase 1-2 tool layer becomes the service layer unchanged. |
| Metadata DB | SQLite locally, Postgres Flexible Server on Azure (same SQLAlchemy models) | Users, runs, change sets, approvals, audit. Files stay out of the DB. |
| Files | Local `runs/` folder now; Azure Blob later behind a small `FileStore` interface | Inputs, versioned inputs, output workbooks. |
| Solver jobs | A worker process fed by a queue (local: DB-backed queue; Azure: Storage queue). The API never runs the solver. | A two-mode run takes about 5 min. It must not block a request and it needs one-at-a-time control. |
| Assistant | Claude Agent SDK as today, behind an `AgentRuntime` protocol. Streams to the browser over SSE. | Proven in Phase 2. The protocol lets us swap to the plain Messages API if Phase 4 shows the SDK is too heavy per user. |
| Approvals | The `can_use_tool` gate waits on an approval record; the browser shows an approval card; `POST /approvals/{id}` resolves it | Replaces the terminal `input()`. |
| Web | React 18, TypeScript strict, Vite, built from `@godrej-consumer-products-gcpl/shared-ui` and the Godrej black and white theme | GCPL standard. |
| Tests | pytest (90 % gate), Vitest and Testing Library, Cypress for the main journeys | GCPL standard. |
| Layout | One folder now: `api/`, `web/`, `worker/`, `solver/` (unchanged), `docs/`. Split into repos later (`<slug>-api`, `-web`, `-infra`). | One checkout is quicker to build and review. The split skill exists. |

## Screens

1. Sign in.
2. Inputs: pick or upload a workbook, see the check results, see which `Run_Control` rows are unconfirmed.
3. Runs: start Unconstrained, Constrained or both, with status and an approval step.
4. Run detail: Dashboard numbers read from the output, the lever order, downloads of the workbook, the material banner on material views.
5. Compare: before and after for any two runs of the same mode.
6. Changes: pending change sets with the exact diff; approve or reject.
7. Audit: who proposed, approved, ran and refused what.
8. Assistant sidebar on every screen, with tool-call chips and approval cards.

## Permissions (to confirm; `config/roles.json` is still an assumption)

| Action | viewer | planner | approver |
|---|---|---|---|
| Read inputs, outputs, compare, audit | yes | yes | yes |
| Propose a change | no | yes | yes |
| Approve and apply a change | no | no | yes, **never one's own proposal** |
| Approve and start a run | no | no | yes |
| Upload an input | no | yes | yes |

The GCPL agentic standard says an agent never approves its own write and approval comes from a different person than the requester. Phase 2 lets the approver approve what they proposed themselves (the demo did). Phase 3 would block that.

## Out of scope for Phase 3

Terraform, deployment, Entra app registration, running a PSI build end to end (no PSI file yet), a re-optimised procurement plan, any change to the solver.

## Risks

- The shared UI package is not reachable from this machine (the registry returns 404 without access). Screens cannot be built to the standard until access is set up, or until we use an adapter.
- The Agent SDK starts a Claude Code process per chat session. Fine for a few planners; the cost per session gets measured in Phase 4.
- An API key or Azure Claude endpoint is needed before real users (a personal subscription login is not for a shared app).
- Workbooks are checked by the tests and by reading cells, not opened in Excel.

## Decisions needed

1. Assistant runtime for the web: keep the Agent SDK behind a protocol (recommended), or write a plain Messages API loop now.
2. Sign-in: seeded local users for the prototype and company SSO later (recommended), or company SSO from the start (needs an Entra app registration by IT).
3. Shared UI package access: you set up registry access, or I build the screens behind a local adapter and swap later.
4. Repo layout: one folder now (recommended), or three repos now.
5. Roles table above: confirmed, or what should change.
