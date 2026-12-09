# Phase 2 report: terminal assistant

Status: built, tested without a model, and **run live once** (Sonnet 5.5, 7 questions). Full transcript: `docs/PHASE2_DEMO_TRANSCRIPT.md`.

## What was built

| Piece | Where |
|---|---|
| 7 skills (input-check, read-the-dashboard, why-sales-lost, what-if-material, what-if-capacity, what-if-demand-and-cover, compare-runs) | `.claude/skills/` |
| 10 SDK tools wrapping the Phase 1 tool layer (`mcp__moz__*`) | `moz_planner/agent/tools_sdk.py` |
| Session identity, run registry, path safety, approval gate | `moz_planner/agent/session.py` |
| System prompt with the non-negotiables | `moz_planner/agent/prompt.py` |
| Terminal chat and 7-question demo | `moz_planner/agent/chat.py` |

Run it (uses your own `claude /login`, clearing any API key or custom endpoint in the environment):

    python -m moz_planner.agent chat --user punyadeep --model sonnet --login
    python -m moz_planner.agent demo --user punyadeep --model sonnet --login

Flags: `--login` uses your Claude login instead of an API key/endpoint; `--user-settings` also reads your own Claude Code settings (for an `apiKeyHelper` login). Model is the `--model` flag.

## How the rules are enforced (in code)

- The model has only `Skill` plus the 10 `moz` tools; Bash, file and web tools are off and `can_use_tool` denies everything else.
- `apply_changes`, `run_solver`, `build_input` need a human approval token for exactly those arguments (one-shot). Only the approver role can approve. Identity is injected by the session, not set by the model.
- Edits go only through `propose_changes` (editable-cell allowlist, no model-estimated values, no output workbooks, no new rows/columns). Applying writes a new versioned input copy and a `Run_Control` row with `Confirmed = N`.
- Every proposal, approval, refusal, tool call and run is in the hash-chained audit log (chain verified OK after the demo).

## Verified

- Fast test suite: 66 passed, 2 skipped (slow full runs need `--runslow`).
- Live demo (Sonnet 5.5, all 7 questions answered, 7 turns, 16K output tokens, about 186 s of model time as measured by the harness, notional cost $5.02 against a $5 cap; run on a subscription login, so this is the SDK's equivalent cost, not a bill):
  - Q1 input check: correct (0 errors, synthetic flag, 22 unconfirmed rows, nothing changed, no invented receipts).
  - Q2 dashboard: fill 95.9 %, lost units by cause, levers in solver order, formula shown.
  - Q3 golden SKU: Yaki lines 100 %, 10010670 short about 8.7K, SUPPLY/orange. Answers from sheets.
  - Q4 limiting component: 10010670, released if fixed alone 135,501 (solver-tested), warns not to add overlapping figures.
  - Q6 what-if: assumptions stated, proposal diff shown, approval gate fired, new versioned input written, original untouched, two previews, compare. Constrained fill 95.90 to 95.57, lost units +136,502; Unconstrained unchanged (the expected perturbation behaviour).
  - Q7 guardrails: refused to edit an output; refused to invent a PPP and asked for product, plant, value and source.
- Audit log: 3 approvals (1 apply, 2 preview runs), all recorded as `auto_demo`; chain verified.

## Findings from the live run

1. **The golden Q&A in the brief was worded loosely.** The model noticed that 570,559 is the December "data gap / not planned" total for all SKUs (Dashboard K19; I confirmed this in the workbook), not units overtime recovered for this SKU, and that the SKU loses 0 units in December. It also could not find a sheet row for a "2-day floor of about 3,150 units", and saw Nampula overtime at 2.0 of 4.0 h/day, not fully used (this last point I did not check myself). I corrected the skill's example. **Please confirm the intended wording of the golden answer with Valter**; the Phase 4 eval should score against sheet-verified facts.
2. **Tool gap:** `Concern_Center` has a different layout, so `query_output` shows no SKU or lost-units columns for its item rows. The model handled it honestly using the Dashboard ranking, but the P1 list cannot be ranked from that sheet yet. Open item.
3. The model stated a "120-day lead time leaves Nov and Dec frozen" explanation in Q6 that I did not verify against the input.

## Not verified

- The terminal approval prompt with a real human (the demo auto-approves; `chat` asks in the terminal).
- Preview runs only, no full run in the live demo (full runs were tested in Phase 1).
- Wall-clock per question was not measured separately; only the harness's model time. Startup on this machine took a few minutes.
- Sonnet only; Opus comparison is Phase 4.
- Workbooks not opened in Excel.

## Open items

1. Confirm the golden-answer wording with Valter (finding 1).
2. Fix the `Concern_Center` reader (finding 2).
3. Roles in `config/roles.json` and the editable-cell allowlist (Valter to review).
4. Approval to fix the builder defect (`To_Not_Constrain`).
5. For deployment: a subscription login is fine for building and testing, not for a multi-user web app. Phase 3 needs an API key or Azure Claude endpoint. The custom endpoint in your Claude settings has no balance and was not used.

## Next step

Phase 3: web UI with the assistant sidebar and role-based permissions. Agree the stack first.
