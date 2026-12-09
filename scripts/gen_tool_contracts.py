"""Writes docs/tool-contracts.md from contract.json and the tools the gateway actually registers, so the doc cannot drift:
    PYTHONPATH=. python scripts/gen_tool_contracts.py          (tests/test_agent_contract.py fails when the file is out of date)"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from moz_planner.agent.contract import CONTRACT  # noqa: E402
from moz_planner.agent.session import Session  # noqa: E402
from moz_planner.agent.tools_sdk import build_tools  # noqa: E402

OUT = ROOT / "docs" / "tool-contracts.md"


def render() -> str:
    tools = {t.name: t for t in build_tools(Session(user="guest", current_input="x"))}
    L = ["# Tool contracts (generated: do not edit by hand)", "",
         "Source: `moz_planner/agent/contract.json` and the tool registry in `moz_planner/agent/tools_sdk.py`. Regenerate with `PYTHONPATH=. python scripts/gen_tool_contracts.py`.", "",
         f"Server `moz` version `1.0.0`. Owner: {CONTRACT['owner']}.", "",
         "Every call: allowlist (only these tools exist for the model), permission by role, repeated-call limit "
         f"({CONTRACT['limits']['repeat_call_limit']} identical calls per turn, then `loop_detected`), approval for writes by a different person than the requester, "
         "and the result is cleaned of instruction-like text and secrets before the model reads it. Failures return a short code: `tool_denied`, `loop_detected`, `tool_error`; "
         "a write without approval is refused with no request raised (`needs_approval`).", "",
         "| Tool | Read or write | Permission | Arguments (* required) | Purpose |", "|---|---|---|---|---|"]
    for name, spec in CONTRACT["tools"].items():
        t = tools[name]
        schema = t.input_schema
        props = schema.get("properties", {})
        req = set(schema.get("required", []))
        args = ", ".join(f"{p}{'*' if p in req else ''}" for p in props) or "none"
        purpose = t.description.replace("|", "/").replace("\n", " ")
        L.append(f"| `{name}` | {'WRITE (approval)' if spec['write'] else 'read'} | {spec['permission']} | {args} | {purpose} |")
        if spec.get("note"):
            L.append(f"|  |  |  |  | Note: {spec['note']} |")
    L += ["", "## Approval", "", "```json", json.dumps(CONTRACT["approval"], indent=2), "```", ""]
    return "\n".join(L)


if __name__ == "__main__":
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")
