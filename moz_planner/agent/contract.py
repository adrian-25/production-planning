"""The agent contract (contract.json): tools, permissions, approval rule, limits, memory and trace fields, in one file.
An unknown field, a missing field or a tool without a read/write flag fails the load and names the file (GCPL agentic standard).
GATED and READ_ONLY, which the gateway and the permission callback use, are derived from here, so there is one list of tools."""
import json
import pathlib
from typing import Any

CONTRACT_FILE = pathlib.Path(__file__).with_name("contract.json")

_TOP = {"name", "version", "owner", "description", "tools", "approval", "limits", "memory", "observability", "output"}
_TOOL = {"write", "permission", "note"}
_APPROVAL = {"required_for", "approver_differs_from_requester", "one_shot_token"}
_LIMITS = {"max_turns", "repeat_call_limit", "max_message_chars", "approval_timeout"}
_MEMORY = {"conversation_state", "long_term_memory", "rag", "personal_data_stored"}
_OBS = {"trace_fields", "never_recorded", "sink"}


class ContractError(Exception):
    pass


def _check_keys(where: str, got: dict, allowed: set[str], required: set[str]) -> None:
    unknown = set(got) - allowed
    if unknown:
        raise ContractError(f"{CONTRACT_FILE.name}: unknown field(s) in {where}: {sorted(unknown)}")
    missing = required - set(got)
    if missing:
        raise ContractError(f"{CONTRACT_FILE.name}: missing field(s) in {where}: {sorted(missing)}")


def load(path: pathlib.Path = CONTRACT_FILE) -> dict[str, Any]:
    try:
        c = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ContractError(f"{path.name}: cannot be read: {e}") from e
    _check_keys("the contract", c, _TOP, _TOP)
    _check_keys("approval", c["approval"], _APPROVAL, _APPROVAL)
    _check_keys("limits", c["limits"], _LIMITS, _LIMITS)
    _check_keys("memory", c["memory"], _MEMORY, _MEMORY)
    _check_keys("observability", c["observability"], _OBS, _OBS)
    for name, t in c["tools"].items():
        _check_keys(f"tool {name}", t, _TOOL, {"write", "permission"})
        if not isinstance(t["write"], bool):
            raise ContractError(f"{path.name}: tool {name}: 'write' must be true or false")
    unknown_gated = set(c["approval"]["required_for"]) - set(c["tools"])
    if unknown_gated:
        raise ContractError(f"{path.name}: approval.required_for names tools that do not exist: {sorted(unknown_gated)}")
    writes = {n for n, t in c["tools"].items() if t["write"]}
    if writes != set(c["approval"]["required_for"]):
        raise ContractError(f"{path.name}: every write tool, and only those, must need approval (writes {sorted(writes)}, approval {sorted(c['approval']['required_for'])})")
    return c


CONTRACT = load()
GATED = set(CONTRACT["approval"]["required_for"])
READ_ONLY = set(CONTRACT["tools"]) - GATED
LIMITS = CONTRACT["limits"]
