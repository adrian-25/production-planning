# ADR 0001: Deviations from the default GCPL shape (prototype)

Status: accepted for stage 0 only. Date: 4 Dec 2026. Owner: not named yet.

## Context
The GCPL standard assumes three repositories, Postgres, the shared UI package, Entra SSO and Azure App Service. This project began as one folder around a pinned solver, on a laptop, with no access to the shared package registry.

## Decisions and consequences
| Deviation | Why now | Cost accepted | Fix before Dev |
| --- | --- | --- | --- |
| One folder, not three repositories | The solver, tool layer, API and web share fixtures and tests | The three-repo checks (A) fail | Split with `gcpl-tech-monorepo-to-multirepo-split` |
| SQLite, not Postgres | Runs anywhere, no install; models avoid Postgres-only types | Postgres never run; concurrency untested | Add a driver, run both migrations on Postgres |
| Local `src/ui` adapter, not shared-ui | The package cannot be installed from this machine | Screens must be re-pointed; Cypress and MUI behaviour untested | Install the package, change `src/ui/index.ts` only |
| Local accounts, sessions in the database (not argon2 and JWT, no SSO) | A server-side revocable session; scrypt from the standard library | The standard names argon2 and a signed token | Entra SSO replaces both |
| Unprefixed API paths (no `/api/v1`) | The web client, proxy and tests all use them | Differs from the standard | Decide with the Azure routing |
| DB job queue with a separate worker, not Storage queues | Same pattern, no Azure | Not the Azure shape | Move to queues with the infra work |
| Public demo logins | Local demos | Dangerous anywhere else | The API refuses them unless `APP_ENV=local` (tested) |

## Consequences
The prototype stays at stage 0 (`READINESS.md`). None of these needs a business decision except who owns the assistant.
