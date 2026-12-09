# Tool contracts (generated: do not edit by hand)

Source: `moz_planner/agent/contract.json` and the tool registry in `moz_planner/agent/tools_sdk.py`. Regenerate with `PYTHONPATH=. python scripts/gen_tool_contracts.py`.

Server `moz` version `1.0.0`. Owner: NOT YET NAMED: Punyadeep to name the owner (OPEN_ITEMS.md).

Every call: allowlist (only these tools exist for the model), permission by role, repeated-call limit (3 identical calls per turn, then `loop_detected`), approval for writes by a different person than the requester, and the result is cleaned of instruction-like text and secrets before the model reads it. Failures return a short code: `tool_denied`, `loop_detected`, `tool_error`; a write without approval is refused with no request raised (`needs_approval`).

| Tool | Read or write | Permission | Arguments (* required) | Purpose |
|---|---|---|---|---|
| `session_state` | read | read | none | Who the user is and their role, the current input file, known inputs, known runs ('name/mode' references), change sets and which tools need human approval. Call first. |
| `inspect_input` | read | read | path* | Summary of an input workbook: horizon, counts, unconfirmed Run_Control rows, Input_Checks by priority. Read-only. |
| `validate_input` | read | read | path* | Sanity checks on an input workbook (ERROR/WARN/INFO). Read-only; never fixes anything. |
| `query_input` | read | read | path*, sheet*, filters, columns, limit | Read rows of one INPUT sheet with filters (header row 3). Use it to read the current 'old' value before proposing a change. |
| `query_output` | read | read | run*, sheet*, filters, columns, limit, row_from, row_to | Read a sheet of a full solver OUTPUT workbook with filters (table sheets: header row 5) or raw rows (Dashboard, Run_Metadata, Executive_Summary, Dash_Data). 'run' is 'name/mode'. Material sheets carry the mandatory banner. |
| `compare_runs` | read | read | before*, after*, label_before, label_after | Deterministic before/after diff of two runs of the SAME plan mode ('name/mode' references, e.g. base[preview]/constrained). Quote its numbers; never recompute. |
| `navigate_ui` | read | read | screen*, run, sheet, filter_column, filter_value, filter_op, input, change, before, after | Open a screen of the web app for the user (no effect in the terminal). screen: inputs / runs / run / compare / changes / approvals / audit. run: 'name/mode' (with optional sheet from Dashboard, Executive_Summary, Loss_Explainer, Material_Bottlenecks, Component_Traceability, Line_Utilisation, Cover_Bands, FG_Production_Plan, and optional filter_column + filter_value [+ filter_op eq/contains] to filter the table), input: an input file path, change: a change set id, before/after: two runs to compare. Moves nothing and changes no data. |
| `export_table` | read | read | run, input_path, sheet*, filters, columns, title | Create an Excel file (a new artifact the user can download) from a TABLE sheet of a full run (run) or of an input workbook (input_path), with the same filters/columns as query_output / query_input. Values are copied, never recalculated; a Source sheet records where they came from; material sheets carry the mandatory banner. Up to 5000 rows. Never edits an input or an output. |
| `export_comparison` | read | read | before*, after*, label_before, label_after | Create an Excel file of the before/after comparison of two runs of the same plan mode (the same numbers compare_runs returns). |
| `propose_changes` | read | propose_changes | input_path*, reason*, assumptions*, changes* | Propose input changes. Writes NOTHING to the input: validates against the editable-cell allowlist and shows the diff. change = {sheet, key:{col:value}, column, old, new, reason, source}. new may be a value, {"scale":x} or {"add":x}. source must be user_stated, psi or planner_decision (never your own estimate). old = current value (null if blank). assumptions (required): the plain-language assumptions behind the change; the approver sees them and they are recorded in the input. |
|  |  |  |  | Note: Writes only a pending proposal file; no input cell and no number moves until apply_changes. |
| `apply_changes` | WRITE (approval) | apply_changes | change_set_id* | Apply a pending change set: writes a NEW versioned input copy. A human must approve first; the system asks them. |
| `run_solver` | WRITE (approval) | run_solver | input_path*, name*, mode, preview | Run the solver. preview=true: about 15 s, summary only, no cause buckets. preview=false: full workbooks, about 6 to 7 min for both modes. A human must approve first. Output name: letters, digits, _ . - |
| `build_input` | WRITE (approval) | run_solver | psi_path*, previous_input*, out_path*, first_month, fy_start_year | Build a new month's input from a PSI .xlsb and the previous input. Only when a PSI file is provided; a human must approve first. |

## Approval

```json
{
  "required_for": [
    "apply_changes",
    "run_solver",
    "build_input"
  ],
  "approver_differs_from_requester": true,
  "one_shot_token": true
}
```
