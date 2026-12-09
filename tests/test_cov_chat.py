"""The terminal assistant (chat loop, demo harness, argument parsing) driven with a fake model client and a scripted keyboard. No model, no network."""
import asyncio
from typing import ClassVar
import sys

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, ToolUseBlock

from conftest import NOV_IN
from moz_planner.agent import chat
from moz_planner.agent.session import Session


def result(**over):
    kw = dict(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s", total_cost_usd=0.25, usage={"input_tokens": 10, "output_tokens": 3, "cache_read_input_tokens": 2})
    kw.update(over)
    return ResultMessage(**kw)


class ScriptedClient:
    """Stands in for ClaudeSDKClient: replies to each query with one text block, one tool call and a result."""
    instances: ClassVar[list] = []

    def __init__(self, options):
        self.options, self.queries = options, []
        ScriptedClient.instances.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def query(self, text):
        self.queries.append(text)

    async def receive_response(self):
        yield AssistantMessage(content=[TextBlock(text="  "), TextBlock(text=f"answer to: {self.queries[-1]}"), ToolUseBlock(id="t1", name="mcp__moz__session_state", input={"a": "x" * 400})], model="fake")
        yield result()


@pytest.fixture(autouse=True)
def _fresh(sandbox):
    """Every test writes its audit lines into a temp folder, never into the real runs/ folder."""
    ScriptedClient.instances.clear()


def keyboard(monkeypatch, *lines):
    it = iter(lines)

    def fake_input(prompt=""):
        try:
            v = next(it)
        except StopIteration:
            raise EOFError from None
        if isinstance(v, BaseException):
            raise v
        return v
    monkeypatch.setattr("builtins.input", fake_input)


def test_short_truncates_long_json_and_keeps_short_json():
    assert chat._short({"a": 1}) == '{"a": 1}'
    long = chat._short({"a": "x" * 400}, 50)
    assert long.endswith("...") and len(long) == 53


def test_ask_prints_text_and_tool_calls_and_adds_up_the_stats(capsys):
    sess = Session("valter", str(NOV_IN))
    stats, tr = {}, []
    client = ScriptedClient(None)
    asyncio.run(chat.ask(client, "hello", tr, stats, sess))
    asyncio.run(chat.ask(client, "again", tr, stats, sess))
    out = capsys.readouterr().out
    assert "answer to: hello" in out and "[tool] session_state" in out and "mcp__moz__" not in out
    assert [w for w, _ in tr] == ["user", "assistant", "tool"] * 2          # the blank text block is not recorded
    assert stats["turns"] == 2 and stats["cost_usd"] == 0.5 and stats["input_tokens"] == 20 and stats["output_tokens"] == 6 and stats["cache_read_input_tokens"] == 4
    assert "cache_creation_input_tokens" in stats and stats["cache_creation_input_tokens"] == 0 and stats["seconds"] >= 0


def test_ask_reports_an_error_result_and_works_without_a_session(capsys):
    class ErrClient(ScriptedClient):
        async def receive_response(self):
            yield result(is_error=True, subtype="error_max_turns", errors=["too many turns"], total_cost_usd=None, usage=None)
    stats: dict = {}
    asyncio.run(chat.ask(ErrClient(None), "q", [], stats))
    assert "[error] error_max_turns ['too many turns']" in capsys.readouterr().out
    assert stats["turns"] == 1 and stats["cost_usd"] == 0.0 and stats["input_tokens"] == 0


def test_terminal_ask_accepts_only_yes(monkeypatch):
    for typed, expected in (("y", True), (" YES ", True), ("n", False), ("", False), ("maybe", False)):
        keyboard(monkeypatch, typed)
        assert chat._terminal_ask("approve?") is expected


def test_chat_loop_skips_blank_lines_and_stops_on_exit(monkeypatch, capsys):
    monkeypatch.setattr(chat, "ClaudeSDKClient", ScriptedClient)
    keyboard(monkeypatch, "", "   ", "what is the fill rate?", "EXIT", "never reached")
    asyncio.run(chat.chat("valter", NOV_IN, "sonnet"))
    out = capsys.readouterr().out
    assert "user valter (planner)" in out and "Type 'exit' to quit" in out and "answer to: what is the fill rate?" in out
    assert ScriptedClient.instances[0].queries == ["what is the fill rate?"]
    assert "'turns': 1" in out                                      # the stats are printed at the end


def test_chat_loop_ends_cleanly_when_the_keyboard_closes(monkeypatch, capsys):
    monkeypatch.setattr(chat, "ClaudeSDKClient", ScriptedClient)
    keyboard(monkeypatch, "hi")                                     # then EOF
    asyncio.run(chat.chat("punyadeep", NOV_IN, "sonnet", user_settings=True, env=chat.SUBSCRIPTION_ENV))
    opts = ScriptedClient.instances[0].options
    assert opts.setting_sources == ["user", "project"] and opts.skills == chat.PROJECT_SKILLS and opts.env == chat.SUBSCRIPTION_ENV
    assert ScriptedClient.instances[0].queries == ["hi"] and "turns" in capsys.readouterr().out


def test_chat_session_notice_and_human_approval_are_wired_to_the_terminal(monkeypatch, capsys):
    """The chat's Session asks the person at the keyboard and posts assumption notices to the terminal."""
    captured = {}

    class Spy(ScriptedClient):
        def __init__(self, options):
            super().__init__(options)
            captured["can_use_tool"] = options.can_use_tool
    monkeypatch.setattr(chat, "ClaudeSDKClient", Spy)
    keyboard(monkeypatch, "exit")
    asyncio.run(chat.chat("punyadeep", NOV_IN, "sonnet"))
    # run_solver is gated: the approver is asked at the keyboard
    keyboard(monkeypatch, "n")
    verdict = asyncio.run(captured["can_use_tool"]("mcp__moz__run_solver", {"input_path": str(NOV_IN), "name": "chat_x", "preview": True}, None))
    assert verdict.behavior == "deny" and "declined" in verdict.message
    assert "APPROVAL REQUESTED" in capsys.readouterr().out


def test_demo_writes_the_transcript_and_marks_approvals_as_automatic(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(chat, "ClaudeSDKClient", ScriptedClient)
    monkeypatch.setenv("MOZ_ALLOW_SELF_APPROVAL", "0")
    out = tmp_path / "demo.md"
    asyncio.run(chat.demo("punyadeep", "sonnet", out, NOV_IN, 1.5))
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# Phase 2 demo transcript") and "AUTO-APPROVED by the demo harness" in text and "role approver" in text
    assert all(q in text for q in chat.DEMO_QUESTIONS[:1]) and "`[tool] session_state" in text and "**assistant**" in text
    assert len(ScriptedClient.instances[0].queries) == len(chat.DEMO_QUESTIONS)
    assert "Totals: " in text and f'"turns": {len(chat.DEMO_QUESTIONS)}' in text
    assert ScriptedClient.instances[0].options.max_budget_usd == 1.5
    assert "=== Q1:" in capsys.readouterr().out


def test_main_dispatches_chat_and_demo_with_their_options(monkeypatch):
    seen = {}

    async def fake_chat(*a):
        seen["chat"] = a

    async def fake_demo(*a):
        seen["demo"] = a
    monkeypatch.setattr(chat, "chat", fake_chat)
    monkeypatch.setattr(chat, "demo", fake_demo)
    chat.main(["chat", "--user", "valter", "--input", "x.xlsx"])
    assert seen["chat"] == ("valter", "x.xlsx", "sonnet", False, None)
    chat.main(["demo", "--user", "punyadeep", "--model", "opus", "--out", "o.md", "--budget", "2", "--login", "--user-settings"])
    assert seen["demo"] == ("punyadeep", "opus", "o.md", str(chat.config.ROOT / "fixtures/inputs/SYNTHETIC_Dec26_input.xlsx"), 2.0, True, chat.SUBSCRIPTION_ENV)


def test_main_requires_a_command_and_a_user():
    with pytest.raises(SystemExit):
        chat.main([])
    with pytest.raises(SystemExit):
        chat.main(["chat"])


def test_stdout_is_reconfigured_for_utf8(monkeypatch):
    calls = []

    class Out:
        def reconfigure(self, **kw):
            calls.append(kw)

        def write(self, s):
            return len(s)

        def flush(self):
            pass

    async def fake_chat(*a):
        return None
    monkeypatch.setattr(chat, "chat", fake_chat)
    monkeypatch.setattr(sys, "stdout", Out())
    chat.main(["chat", "--user", "valter"])
    assert calls == [{"encoding": "utf-8"}]
