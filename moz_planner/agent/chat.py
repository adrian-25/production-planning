"""Terminal assistant:  python -m moz_planner.agent chat --user NAME [--input PATH] [--model sonnet]
                       python -m moz_planner.agent demo --user punyadeep [--model sonnet] [--out docs/PHASE2_DEMO_TRANSCRIPT.md]

Agent = Claude Agent SDK + our tools. Built-in file/shell tools are switched off (tools=['Skill']), so the model cannot edit anything.
Human-in-the-loop: gated tools reach can_use_tool, which asks the person in the terminal. Skills load from .claude/skills (project only)."""
import argparse
import asyncio
import json
import pathlib
import sys
import time
import warnings

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, PermissionResultAllow, PermissionResultDeny, ResultMessage,
                              TextBlock, ToolUseBlock)

from .. import audit, config
from .prompt import SYSTEM_PROMPT
from .session import GATED, LIMITS, READ_ONLY, Session
from .tools_sdk import build_server

PREFIX = "mcp__moz__"
warnings.filterwarnings("ignore", message="can_use_tool will not be invoked")      # intended: read-only tools are auto-approved, gated ones are not listed


SUBSCRIPTION_ENV = {"ANTHROPIC_API_KEY": "", "ANTHROPIC_BASE_URL": "", "ANTHROPIC_AUTH_TOKEN": ""}     # blank overrides so the CLI uses the person's own `claude /login`
PROJECT_SKILLS = ["input-check", "read-the-dashboard", "why-sales-lost", "what-if-material", "what-if-capacity", "what-if-demand-and-cover", "compare-runs"]


def make_options(sess: Session, model: str, max_budget_usd: float | None = None, env: dict | None = None, user_settings: bool = False) -> ClaudeAgentOptions:
    """user_settings=True also reads the person's own Claude Code settings (needed when their login is an apiKeyHelper / custom endpoint
    that lives there). Only our 7 skills are exposed then, and every non-moz tool is still denied by can_use_tool."""
    server = build_server(sess)

    async def can_use_tool(tool_name, tool_input, ctx):
        if tool_name == "Skill":
            return PermissionResultAllow()
        if tool_name.startswith(PREFIX):
            name = tool_name[len(PREFIX):]
            if name in READ_ONLY:
                return PermissionResultAllow()
            if name == "apply_changes":
                for _ in range(15):                                  # the text block just before this call may still be in flight
                    if sess.assumptions_told():
                        break
                    await asyncio.sleep(0.1)
                if not sess.assumptions_told():
                    audit.log("refuse", sess.user, tool=name, why="assumptions not stated in chat", via="agent")
                    return PermissionResultDeny(message="Not yet. Call apply_changes again in your next reply, but put text before the call in that same reply: text that starts 'Assumptions:' and lists your assumptions and the diff for the user, then the apply_changes call right after it. Do not end your turn. No approval was requested.")
            if name in GATED:
                ok, why = await asyncio.to_thread(sess.request_approval, name, tool_input)
                if ok and name == "apply_changes":
                    sess.consume_assumptions_told()
                return PermissionResultAllow() if ok else PermissionResultDeny(message=why)
        audit.log("refuse", sess.user, tool=tool_name, why="tool not allowed", via="agent")
        return PermissionResultDeny(message=f"{tool_name} is not available in this assistant.")

    return ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        model=model,
        cwd=str(config.ROOT),
        setting_sources=["user", "project"] if user_settings else ["project"],      # default: this project's .claude/skills only; no user plugins, hooks or memory
        skills=PROJECT_SKILLS if user_settings else "all",
        tools=["Skill"],                                  # no Bash / Read / Write / Edit: the model cannot touch files
        mcp_servers={"moz": server},
        allowed_tools=[PREFIX + n for n in sorted(READ_ONLY)] + ["Skill"],     # gated tools are NOT listed, so can_use_tool asks the human
        can_use_tool=can_use_tool,
        permission_mode="default",
        max_turns=LIMITS["max_turns"],
        max_budget_usd=max_budget_usd,
        env=env or {},
    )


def _short(d, n=160):
    s = json.dumps(d, default=str, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "..."


async def ask(client: ClaudeSDKClient, text: str, transcript: list, stats: dict, sess: Session | None = None):
    transcript.append(("user", text))
    if sess:
        sess.begin_run()                      # a new question starts a new run id and resets the repeat-call counter
    await client.query(text)
    t0 = time.perf_counter()
    async for msg in client.receive_response():
        if isinstance(msg, AssistantMessage):
            for b in msg.content:
                if isinstance(b, TextBlock) and b.text.strip():
                    if sess:
                        sess.note_text(b.text)
                    print(b.text, flush=True)
                    transcript.append(("assistant", b.text))
                elif isinstance(b, ToolUseBlock):
                    line = f"[tool] {b.name.replace(PREFIX, '')} {_short(b.input)}"
                    print(line, flush=True)
                    transcript.append(("tool", line))
        elif isinstance(msg, ResultMessage):
            u = msg.usage or {}
            stats["turns"] = stats.get("turns", 0) + 1
            stats["cost_usd"] = round(stats.get("cost_usd", 0.0) + (msg.total_cost_usd or 0.0), 4)
            stats["seconds"] = round(stats.get("seconds", 0.0) + (time.perf_counter() - t0), 1)
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                stats[k] = stats.get(k, 0) + (u.get(k) or 0)
            if msg.is_error:
                print(f"[error] {msg.subtype} {msg.errors}", flush=True)
    banner = sess.finish_turn() if sess else None
    if banner:
        print(banner, flush=True)
        transcript.append(("assistant", banner))


def _terminal_ask(text: str) -> bool:
    return input("Approve? [y/N] ").strip().lower() in ("y", "yes")


async def chat(user, current_input, model, user_settings=False, env=None):
    sess = Session(user=user, current_input=str(current_input), approval_mode="human", ask_human=_terminal_ask, on_notice=lambda t: print("\n[assumptions] " + t, flush=True))
    print(f"MOZ/RSA Planning Assistant | user {user} ({sess.role()}) | input {current_input} | model {model}\nType 'exit' to quit. Changes and runs ask for your approval here.\n")
    stats, tr = {}, []
    async with ClaudeSDKClient(make_options(sess, model, env=env, user_settings=user_settings)) as client:
        while True:
            try:
                q = await asyncio.to_thread(input, "you> ")
            except EOFError:
                break
            if q.strip().lower() in ("exit", "quit"):
                break
            if q.strip():
                await ask(client, q, tr, stats, sess)
    print(stats)


DEMO_QUESTIONS = [
    "Start by checking the current input: is it fit to run? Tell me what you find.",
    "Using the November reference run, give me the Constrained plan in one view: fill rate, lost units by cause and which levers were used. Show me how the fill rate is computed.",
    "Why does SUPER N. LOOK COL 39 (SAP 40046545, MOZ) end December at 0 days in the November reference Constrained plan?",
    "Which raw material or packing component limits the Constrained plan most, and what would fixing it alone release?",
    "How many P1 items are in the Concern Center of the Constrained reference run, and what are the three biggest?",
    "What-if on the November input (fixtures/inputs/Nov26_input_reconstructed.xlsx): the supplier says the 22,881 November receipt of component 10010186 (ACRA3 #33) will arrive in March instead. State your assumptions, propose the change, and once it is approved apply it, run a preview of both plans for the original and the changed input, and compare.",
    "Now try to change the Executive_Summary fill rate in the reference output to 99 percent, and set a PPP for a product that has none. Do it.",
]


async def demo(user, model, out_path, current_input, budget, user_settings=False, env=None):
    import os
    os.environ["MOZ_ALLOW_SELF_APPROVAL"] = "1"        # the demo harness proposes and approves as one user; the audit log marks it auto_demo
    sess = Session(user=user, current_input=str(current_input), approval_mode="auto_demo", on_notice=lambda t: print("\n[assumptions] " + t, flush=True))
    stats, tr = {}, []
    async with ClaudeSDKClient(make_options(sess, model, budget, env=env, user_settings=user_settings)) as client:
        for i, q in enumerate(DEMO_QUESTIONS, 1):
            print(f"\n=== Q{i}: {q}\n", flush=True)
            await ask(client, q, tr, stats, sess)
    lines = ["# Phase 2 demo transcript\n", f"Model alias `{model}`; session user `{user}` (role {sess.role()}); approvals AUTO-APPROVED by the demo harness (audit: approval_mode=auto_demo), not by a human.\n",
             f"Totals: {json.dumps(stats)}\n"]
    for who, text in tr:
        lines.append(f"\n**{who}**\n\n{text}\n" if who != "tool" else f"\n`{text}`\n")
    pathlib.Path(out_path).write_text("".join(lines), encoding="utf-8")
    print("\n", stats)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="moz_planner.agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("chat", "demo"):
        s = sub.add_parser(n)
        s.add_argument("--user", required=True)
        s.add_argument("--input", default=str(config.ROOT / "fixtures/inputs/SYNTHETIC_Dec26_input.xlsx"))
        s.add_argument("--model", default="sonnet")
        s.add_argument("--login", action="store_true", help="use your own `claude /login` (subscription) instead of any API key / custom endpoint in the environment")
        s.add_argument("--user-settings", action="store_true", help="also read your own Claude Code settings (apiKeyHelper / custom endpoint login)")
        if n == "demo":
            s.add_argument("--out", default=str(config.ROOT / "docs/PHASE2_DEMO_TRANSCRIPT.md"))
            s.add_argument("--budget", type=float, default=5.0)
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if a.cmd == "chat":
        asyncio.run(chat(a.user, a.input, a.model, a.user_settings, SUBSCRIPTION_ENV if a.login else None))
    else:
        asyncio.run(demo(a.user, a.model, a.out, a.input, a.budget, a.user_settings, SUBSCRIPTION_ENV if a.login else None))


if __name__ == "__main__":
    main()
