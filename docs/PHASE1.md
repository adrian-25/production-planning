# Phase 1: tool layer (3 Dec 2026)

Plain Python package `moz_planner`, no LLM and no agent framework. The solver in `solver/` is the original file, pinned by SHA-256 (`solver/SHA256SUMS`); every run checks the hash first.

## Tools
| Tool | Function / CLI | Notes |
|---|---|---|
| inspect_input | `python -m moz_planner inspect <input>` | sheets, horizon, SKU/demand counts (matched vs all rows), Run_Control rows with Confirmed = N, Input_Checks by priority and type |
| validate_input | `validate <input>` | V01-V16 findings, ERROR / WARN / INFO. Catches text BOM codes, stray characters, formulas, missing month columns, bad cover bands, stale opening labels |
| build_input | `build <psi> <previous> <out> --user NAME` | wraps the builder, then `verify_carry_forward` (cover bands, lines, overtime, manpower, To_Not_Constrain). **Not run end to end: no PSI** |
| propose_changes / apply_changes | `propose`, `apply`, `reject` | two steps. Proposal writes nothing; apply needs an approver, writes `runs/inputs/<name>_vN.xlsx`, adds a `WHATIF_<id>` Run_Control row (Confirmed = N), re-validates, audits |
| run_solver | `run <input> --name N [--mode both] [--preview] --user NAME` | approver only. Full run uses the official command; preview (about 13 s) uses the solver's own functions without writing workbooks |
| query_output | `query <output> <sheet> [--filter Col:op:val] [--columns a,b] [--limit N]` | read-only; row cap 500 and 60k characters; material sheets carry the mandatory banner; `IN_*` refused |
| compare_runs | `compare <before> <after>` | deterministic diff of two runs of the same plan mode: fill, shortfall, lost by cause, month, overtime, additional MP, SKUs at 0 days, check changes, top SKU loss changes, bottleneck changes |
| audit | `audit [--verify]` | append-only JSON lines with a hash chain |

Guards enforced in code: editable-cell allowlist (`config/editable_cells.json`), value must carry a source (`user_stated` / `psi` / `planner_decision`; model estimates refused), old value must match, no new rows or columns, numeric columns take numbers, cover band between 0 and Safety_Stock_Days, no formulas in solver-read columns, input hash must be unchanged between proposal and approval, roles from `config/roles.json`, run refused on validation ERRORs or a modified solver.

## Verified (all by running it)
- 48 fast tests pass, 2 slow tests pass (`pytest --runslow`, 4 min).
- Slow regression: full two-mode run on the November input is identical cell by cell to both reference workbooks (all sheets except `Run_Metadata` run date and timings); printed totals 404 SKUs, demand 40,722,648.
- Preview regression: fill 96.63 % / 95.90 %, shortfall 1,374,132 / 1,667,981, SKUs at 0 days 20/42/15/9/7 (Constrained), additional MP, overtime hours all equal the reference.
- Perturbation (move ACRA3 #33's 22,881 November receipt to March): Unconstrained unchanged (1,374,132); Constrained 1,667,981 -> 1,804,483 (+136,502, fill 95.90 % -> 95.57 %); full Constrained run lists ACRA3 #33 (10010186) in `Material_Bottlenecks`.
- Guardrails: non-allowlisted cells, output sheets, stale `old` values, model-estimate sources, text in numeric cells, wrong roles, tampered audit chain, modified solver, invalid input all refused (tests).
- The as-received Dec input fails validation with the two real faults; the synthetic Dec input passes with a SYNTHETIC warning and runs (preview: Unconstrained 98.08 %, Constrained 95.65 %).

## Not verified
- Anything in Excel (no workbook opened in Excel by me).
- `build_input` against a real PSI (none available); the builder defect (drops To_Not_Constrain) is detected but not fixed.
- The synthetic December input is derived data, not a PSI build: its numbers say nothing about real December.
- Preview runs give no cause buckets (RM/PM, capacity, data); use a full run for those.
- CLI identity is the typed `--user` name; real login comes in Phase 3. Roles are assumed (question 2 still open).
- No LLM, skills or agent exist yet (Phase 2).

## Open for you
1. Roles: confirm who is planner and approver (`config/roles.json`).
2. Editable-cell allowlist (`config/editable_cells.json`): confirm with Valter.
3. Builder fix for To_Not_Constrain: approve editing `build_moz_rsa_input.py`?
4. Which Claude endpoint is reachable from Azure (decides Phase 2 hosting of the agent).
