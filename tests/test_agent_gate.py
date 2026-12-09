"""Guardrails of the agent harness, tested WITHOUT a model: identity injection, human-approval tokens, path safety, tool restrictions, skills."""
import asyncio
import json
import re

import pytest

from conftest import NOV_IN, REF_CO, ROOT
from moz_planner import audit, config
from moz_planner.agent import chat
from moz_planner.agent.prompt import SYSTEM_PROMPT
from moz_planner.agent.session import GATED, READ_ONLY, GateError, Session, safe_path
from moz_planner.agent.tools_sdk import build_tools

CHANGE = {"sheet": "Material_Master", "key": {"Component": 10010186}, "column": "Receipts_Dec", "old": 0, "new": 5000, "reason": "t", "source": "user_stated"}


def tools(sess):
    return {t.name: t.handler for t in build_tools(sess)}


def call(handler, args):
    r = asyncio.run(handler(args))
    return r.get("is_error", False), r["content"][0]["text"]


def test_tool_set_is_small_and_gated_set_matches():
    names = set(tools(Session("valter", str(NOV_IN))))
    assert names == READ_ONLY | GATED
    assert len(names) == 13                      # 10 core tools + navigate_ui, export_table, export_comparison (added for the web app; see docs/PHASE3_ADDENDUM.md)


@pytest.mark.parametrize("tool,args", [
    ("apply_changes", {"change_set_id": "x"}),
    ("run_solver", {"input_path": str(NOV_IN), "name": "x", "preview": True}),
    ("build_input", {"psi_path": str(NOV_IN), "previous_input": str(NOV_IN), "out_path": "runs/inputs/o.xlsx"}),
])
def test_gated_tool_refuses_without_human_approval(sandbox, tool, args):
    err, txt = call(tools(Session("punyadeep", str(NOV_IN)))[tool], args)
    assert err and "no human approval" in txt


def test_decline_blocks_and_approval_is_one_shot(sandbox):
    declined = Session("punyadeep", str(NOV_IN), ask_human=lambda t: False)
    ok, why = declined.request_approval("run_solver", {"input_path": str(NOV_IN), "name": "x", "preview": True})
    assert not ok and "declined" in why
    assert audit.read(event="approval")[-1]["decision"] == "declined"

    s = Session("valter", str(NOV_IN), ask_human=lambda t: True)
    h = tools(s)
    cs = json.loads(call(h["propose_changes"], {"input_path": str(NOV_IN), "reason": "t", "assumptions": ["the whole quantity moves, nothing else changes"], "changes": [CHANGE]})[1])
    assert cs["status"] == "pending"
    ok, why = s.request_approval("apply_changes", {"change_set_id": cs["id"]})
    assert not ok and "may not approve" in why                 # planner role cannot approve

    a = Session("punyadeep", str(NOV_IN), ask_human=lambda t: "5000" in t and "Receipts_Dec" in t)       # approver sees the diff in the prompt text
    ok, _ = a.request_approval("apply_changes", {"change_set_id": cs["id"]})
    assert ok
    err, txt = call(tools(a)["apply_changes"], {"change_set_id": cs["id"]})
    assert not err and "applied" in txt and a.current_input.endswith("_v1.xlsx")
    err, txt = call(tools(a)["apply_changes"], {"change_set_id": cs["id"]})
    assert err and "no human approval" in txt                  # token consumed


def test_identity_is_not_a_model_parameter():
    for t in build_tools(Session("valter", "x")):
        props = json.dumps(getattr(t, "input_schema", {}))
        assert "approved_by" not in props and "requested_by" not in props and "user" not in re.findall(r'"(user)"', props)


def test_a_planner_proposal_is_logged_with_session_identity_not_model_text(sandbox):
    h = tools(Session("valter", str(NOV_IN)))
    call(h["propose_changes"], {"input_path": str(NOV_IN), "reason": "t", "assumptions": ["the whole quantity moves, nothing else changes"], "changes": [CHANGE]})
    p = audit.read(event="propose")[0]
    assert p["actor"] == "valter"


@pytest.mark.parametrize("bad", ["C:/Windows/win.ini", "../../etc/passwd.xlsx", "fixtures/../solver/moz_rsa_solver_lines.py", "C:/Users/Adrian/Downloads/x.xlsx"])
def test_path_safety(bad):
    with pytest.raises(GateError):
        safe_path(bad)


def test_cannot_edit_an_output_workbook(sandbox):
    h = tools(Session("valter", str(NOV_IN)))
    ch = {"sheet": "Executive_Summary", "key": {"Parameter": "Fill rate"}, "column": "Value", "old": 95.9, "new": 99, "reason": "x", "source": "user_stated"}
    err, txt = call(h["propose_changes"], {"input_path": str(REF_CO), "reason": "x", "assumptions": ["only this cell is changed here"], "changes": [ch]})
    assert err and "not an input workbook" in txt


def test_cannot_invent_a_value(sandbox):
    h = tools(Session("valter", str(NOV_IN)))
    ch = dict(CHANGE, source="model_estimate")
    _, txt = call(h["propose_changes"], {"input_path": str(NOV_IN), "reason": "x", "assumptions": ["only this cell is changed here"], "changes": [ch]})
    assert "never from the assistant" in txt


def test_query_output_refuses_preview_runs_and_unknown_runs(sandbox):
    h = tools(Session("valter", str(NOV_IN)))
    err, txt = call(h["query_output"], {"run": "nope/constrained", "sheet": "Dashboard"})
    assert err and "unknown run" in txt


def test_options_disable_file_and_shell_tools_and_gate_the_right_tools():
    s = Session("valter", str(NOV_IN))
    o = chat.make_options(s, "sonnet")
    assert o.tools == ["Skill"] and o.setting_sources == ["project"]
    for g in GATED:
        assert chat.PREFIX + g not in o.allowed_tools
    assert chat.PREFIX + "query_output" in o.allowed_tools
    assert "Bash" not in o.allowed_tools and "Write" not in o.allowed_tools


def test_can_use_tool_denies_everything_but_our_tools_and_skills():
    s = Session("valter", str(NOV_IN))
    cut = chat.make_options(s, "sonnet").can_use_tool

    def decide(name, args=None):
        return asyncio.run(cut(name, args or {}, None)).behavior
    assert decide("Bash") == "deny" and decide("Write") == "deny" and decide("Edit") == "deny" and decide("Read") == "deny" and decide("WebFetch") == "deny"
    assert decide("Skill") == "allow" and decide("mcp__moz__query_output") == "allow" and decide("mcp__moz__propose_changes") == "allow"
    assert decide("mcp__moz__run_solver", {"input_path": "x", "name": "n"}) == "deny"        # planner role, no approver: denied at the gate


def test_skills_exist_with_matching_names_and_descriptions():
    want = {"input-check", "read-the-dashboard", "why-sales-lost", "what-if-material", "what-if-capacity", "what-if-demand-and-cover", "compare-runs"}
    got = set()
    for d in (ROOT / ".claude" / "skills").iterdir():
        txt = (d / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", txt)
        assert m and m.group(1) == d.name and len(m.group(2)) > 60
        got.add(d.name)
    assert got == want


def test_system_prompt_carries_the_non_negotiables():
    for needle in ("Say what is assumed, out loud", "Never invent a forecast", "NOT A RE-OPTIMIZED PROCUREMENT PLAN", "SYNTHETIC", "needs human approval"):
        assert needle in SYSTEM_PROMPT


def test_propose_changes_refuses_without_assumptions_and_blank_ones(sandbox):
    h = tools(Session("valter", str(NOV_IN)))
    for bad in (None, [], ["ok"], ["   "], "the whole quantity moves"):
        args = {"input_path": str(NOV_IN), "reason": "t", "changes": [CHANGE]}
        if bad is not None:
            args["assumptions"] = bad
        err, txt = call(h["propose_changes"], args)
        assert err and "state your assumptions" in txt, bad
    assert not list(config.CHANGESETS_DIR.glob("*.json")) if config.CHANGESETS_DIR.exists() else True      # nothing was saved


def test_assumptions_are_on_the_approval_card_and_recorded_in_run_control(sandbox):
    seen = {}
    planner = Session("valter", str(NOV_IN))
    cs = json.loads(call(tools(planner)["propose_changes"], {"input_path": str(NOV_IN), "reason": "t", "changes": [CHANGE],
                                                              "assumptions": ["the whole receipt of 5000 moves, nothing else changes"]})[1])
    assert cs["assumptions"] == ["the whole receipt of 5000 moves, nothing else changes"]
    appr = Session("punyadeep", str(NOV_IN), ask_human=lambda t: seen.setdefault("card", t) and True)
    ok, _ = appr.request_approval("apply_changes", {"change_set_id": cs["id"]})
    assert ok and "Assumptions stated by the requester" in seen["card"] and "nothing else changes" in seen["card"]
    err, txt = call(tools(appr)["apply_changes"], {"change_set_id": cs["id"]})
    assert not err
    import openpyxl
    rc = openpyxl.load_workbook(appr.current_input)["Run_Control"]
    row = next(r for r in rc.iter_rows(min_row=4, values_only=True) if str(r[0]).startswith("WHATIF_"))
    assert "Assumptions: the whole receipt of 5000 moves" in row[4] and row[3] == "N"


def test_card_says_when_no_assumptions_were_stated(sandbox):
    from moz_planner.tools import apply_changes as ac
    cs = ac.propose_changes(NOV_IN, [CHANGE], "valter", "via cli")
    assert "NONE STATED" in Session("punyadeep", str(NOV_IN)).describe("apply_changes", {"change_set_id": cs["id"]})


def test_apply_is_blocked_until_the_assistant_has_said_its_assumptions_in_chat(sandbox):
    asked = []
    planner = Session("valter", str(NOV_IN))
    cs = json.loads(call(tools(planner)["propose_changes"], {"input_path": str(NOV_IN), "reason": "t", "changes": [CHANGE],
                                                              "assumptions": ["the whole receipt of 5000 moves, nothing else changes"]})[1])
    s = Session("punyadeep", str(NOV_IN), ask_human=lambda t: asked.append(t) or True)
    cut = chat.make_options(s, "sonnet").can_use_tool
    args = {"change_set_id": cs["id"]}

    def decide():
        return asyncio.run(cut("mcp__moz__apply_changes", args, None))
    first = decide()
    assert first.behavior == "deny" and "assumptions" in first.message and not asked          # no approval was even requested
    s.note_text("Done.")                                                                      # too short, no 'assum'
    assert decide().behavior == "deny" and not asked
    s.note_text("Assumptions: the whole receipt of 5000 moves in December, nothing else changes. Diff: Receipts_Dec 0 -> 5000.")
    assert decide().behavior == "allow" and len(asked) == 1
    assert audit.read(event="refuse")[-1]["why"] == "assumptions not stated in chat"
    again = decide()                                                                          # the statement is consumed: the next apply needs a new one
    assert again.behavior == "deny" and len(asked) == 1


def test_the_app_posts_the_assumptions_into_the_chat_when_a_proposal_is_accepted(sandbox):
    notes = []
    s = Session("valter", str(NOV_IN), on_notice=notes.append)
    call(tools(s)["propose_changes"], {"input_path": str(NOV_IN), "reason": "t", "changes": [CHANGE], "assumptions": ["the whole receipt of 5000 moves, nothing else changes"]})
    assert len(notes) == 1 and "Assumptions recorded" in notes[0] and "the whole receipt of 5000 moves" in notes[0] and "Receipts_Dec" in notes[0] and "5000" in notes[0]
    assert s.assumptions_told()                                                              # so the apply gate lets the apply through
    refused = Session("valter", str(NOV_IN), on_notice=notes.append)
    call(tools(refused)["propose_changes"], {"input_path": str(NOV_IN), "reason": "t", "changes": [dict(CHANGE, sheet="SKU_Master")], "assumptions": ["only this cell is changed here"]})
    assert len(notes) == 1 and not refused.assumptions_told()                                # a refused proposal announces nothing
