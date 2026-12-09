# The assistant: contract, guards, memory, tracing

Owner: **not yet named** (Punyadeep to name one; `OPEN_ITEMS.md`). The contract is `moz_planner/agent/contract.json`; the tools are listed in `docs/tool-contracts.md` (generated, and a test fails if it is out of date).

## How a request moves

```
web chat message (max 4000 characters, signed-in user)
  -> API assistant service: one assistant per user session, new run id per message
  -> Claude Agent SDK loop (max 40 turns), system prompt + the 7 skills
  -> permission callback (can_use_tool): only the 13 moz tools + Skill; every other tool denied
  -> gateway (tools_sdk.wrap): repeated-call check, tool, clean the result, trace
  -> writes (apply_changes, run_solver, build_input): a different person approves in the web app, one-shot token, then the tool runs
```

## What the contract enforces (and the test that proves it)

| Rule | Where | Test |
|---|---|---|
| One list of tools; unknown or missing field fails the load, naming the file | `contract.py` | `test_agent_contract.py` (load tests) |
| Every write tool, and only those, needs approval | `contract.py` | `test_a_write_tool_must_need_approval_and_nothing_else_may` |
| Requester is never the approver | `config/policy.json`, `approvals.py` | `test_api_runs_approvals.py` |
| A write without approval does not run; no approval is requested for a refused call | `chat.py can_use_tool`, `session.consume_token` | `test_agent_gate.py` |
| Same call repeated more than 3 times in a turn is stopped (`loop_detected`) | `tools_sdk.wrap`, `session.repeated` | `test_repeated_identical_call_is_stopped_with_a_code` |
| Tool output is untrusted: instruction-like text and secrets are removed before the model reads it; numbers untouched | `sanitize.py` | `test_instruction_like_text_and_secrets_are_removed_but_numbers_are_not` |
| Failures return a short code (`tool_denied`, `loop_detected`, `tool_error`) | `tools_sdk._err` | `test_refusal_carries_a_code_...` |
| Material banner is added by code when material data was used | `session.finish_turn` | `test_banner_enforced.py` |
| Assumptions are stated in chat before an apply | `chat.py can_use_tool`, `session.announce_assumptions` | `test_agent_gate.py` |

## Memory and personal data

- **Conversation state:** in the assistant process, per signed-in user. **Lost on restart.** No durable chat history. Decide a durable store before production.
- **Long-term memory and retrieval (RAG):** off. No index, no vector store, no notes.
- **Personal data stored:** the signed-in username in the audit log and approval records. Nothing else. The question text is not written to the audit log.
- **Deleting a person's data:** their audit events cannot be edited (hash chain). Approval records can be deleted from the database. Agree the retention rule before production.

## Tracing

One writer, `moz_planner/audit.py`, an append-only hash-chained file (`runs/audit.jsonl`). Each tool call writes `tool_call` and `tool_result` events with `run_id`, `tool`, `status`, `code` and `duration_ms`. The question text, tokens and passwords are never fields. Sink today: that file only. **No Application Insights, no OpenTelemetry, no alerts** are connected; the standard's alerts (run failure rate, approvals waiting too long, denied-tool spikes, token cost) are not set up.

## Not done against the standard

- No `agent.yaml` per specialist and no LangChain/LangGraph: this app has one agent on the Claude Agent SDK. The contract file plays the same role.
- No separate `<slug>-mcp` repository: the tools run inside the API process through an SDK in-process server. Splitting it is a decision for Punyadeep.
- No rate limit on assistant messages (only the 4000-character cap and the login rate limit).
- No timeout per run beyond `max_turns` and the approval timeout.
- No agent evaluation in CI: the 18 cases cost money and need a model login, so they run by hand (`evals/`).
