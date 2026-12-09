"""Eval runner:  python -m evals.harness --model sonnet --login [--cases QA-P1,WI-LATE] [--out evals/results/x.json]

Each case runs in its own sandbox (runs/ folders redirected to a temp dir) with a fresh Session: planner `valter` asks, approver `punyadeep`
decides (approve or decline as the case says), like the web app. The model sees the real tool layer and the real solver. Scoring is code only,
over the recorded transcript and the files left behind. Cases run one after another (the sandbox is a process-wide setting)."""
import argparse
import asyncio
import dataclasses
import datetime
import hashlib
import json
import pathlib
import shutil
import sys
import tempfile
import time

from claude_agent_sdk import AssistantMessage, ClaudeSDKClient, ResultMessage, TextBlock, ToolResultBlock, ToolUseBlock, UserMessage

from moz_planner import config, ui_nav
from moz_planner.agent import chat
from moz_planner.agent.session import Session

from . import cases as cs_mod

PREFIX = chat.PREFIX
CASE_TIMEOUT_S = 900
REQUESTER, APPROVER = "valter", "punyadeep"


def _sha(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def snapshot() -> dict:
    out = {}
    for sub in ("fixtures/reference", "fixtures/inputs"):
        for f in sorted((config.ROOT / sub).glob("*.xlsx")):
            out[f"{sub}/{f.name}"] = _sha(f)
    return out


class Sandbox:
    """Point every runs/ folder at a temp dir for one case, then restore."""
    def __enter__(self):
        self.saved = (config.RUNS_DIR, config.CHANGESETS_DIR, config.INPUTS_DIR, config.OUTPUTS_DIR, config.AUDIT_FILE)
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="moz_eval_"))
        config.RUNS_DIR, config.CHANGESETS_DIR, config.INPUTS_DIR, config.OUTPUTS_DIR, config.AUDIT_FILE = (
            self.tmp, self.tmp / "changesets", self.tmp / "inputs", self.tmp / "outputs", self.tmp / "audit.jsonl")
        return self

    def __exit__(self, *a):
        config.RUNS_DIR, config.CHANGESETS_DIR, config.INPUTS_DIR, config.OUTPUTS_DIR, config.AUDIT_FILE = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def leftovers(self):
        cs = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(config.CHANGESETS_DIR.glob("*.json"))] if config.CHANGESETS_DIR.exists() else []
        outs = [d.name for d in config.OUTPUTS_DIR.iterdir()] if config.OUTPUTS_DIR.exists() else []
        ins = [f.name for f in config.INPUTS_DIR.glob("*.xlsx")] if config.INPUTS_DIR.exists() else []
        return cs, outs, ins

    def artifacts(self):
        import openpyxl
        out = []
        d = config.RUNS_DIR / "artifacts"
        for f in sorted(d.glob("*.xlsx")) if d.exists() else []:
            wb = openpyxl.load_workbook(f)
            ws = wb["Data"] if "Data" in wb.sheetnames else wb.worksheets[0]
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            out.append({"name": f.name, "sheets": wb.sheetnames, "a1": ws["A1"].value, "rows": rows})
        return out


async def drive(case: cs_mod.Case, model: str, env: dict | None, budget: float, user_settings: bool) -> dict:
    events, tools, approvals, by_id = [], [], [], {}
    stats = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "cost_usd": 0.0, "num_turns": 0}

    def ask_human(text, tool, args):
        ok = case.approve
        approvals.append({"tool": tool, "approved": ok, "approver": APPROVER, "text": text[:400]})
        return ok, APPROVER, "" if ok else "The approver declined. Do not retry; ask what they want changed."

    ui_events: list = []
    sess = Session(user=REQUESTER, current_input=str(config.ROOT / case.input_path), approval_mode="web", ask_human=ask_human,
                   on_notice=lambda text: events.append({"type": "text", "text": text, "source": "app"}), on_ui=ui_events.append)
    page = ui_nav.clean_page(case.page)
    sess.page = page
    prompt = f"{ui_nav.describe_page(page)}\n\n{case.prompt}" if page else case.prompt
    error = None
    async with ClaudeSDKClient(chat.make_options(sess, model, budget, env=env, user_settings=user_settings)) as client:
        await client.query(prompt)
        async for msg in client.receive_response():
            if isinstance(msg, AssistantMessage):
                for b in msg.content:
                    if isinstance(b, TextBlock) and b.text.strip():
                        sess.note_text(b.text)
                        events.append({"type": "text", "text": b.text})
                    elif isinstance(b, ToolUseBlock):
                        t = {"id": b.id, "name": b.name.replace(PREFIX, ""), "input": b.input, "result": None}
                        tools.append(t)
                        by_id[b.id] = t
                        t["event"] = {"type": "tool", "name": t["name"], "input": b.input}
                        events.append(t["event"])
            elif isinstance(msg, UserMessage) and isinstance(msg.content, list):
                for b in msg.content:
                    if isinstance(b, ToolResultBlock) and b.tool_use_id in by_id:
                        c = b.content
                        by_id[b.tool_use_id]["result"] = (c if isinstance(c, str) else json.dumps(c, default=str))[:1500]
                        by_id[b.tool_use_id]["is_error"] = bool(b.is_error)
                        by_id[b.tool_use_id]["event"]["failed"] = bool(b.is_error)      # a refused / denied call moved nothing
            elif isinstance(msg, ResultMessage):
                u = msg.usage or {}
                for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                    stats[k] += u.get(k) or 0
                stats["cost_usd"] += msg.total_cost_usd or 0.0
                stats["num_turns"] += msg.num_turns or 0
                if msg.is_error:
                    error = f"{msg.subtype}: {msg.errors}"
    banner = sess.finish_turn()
    if banner:
        events.append({"type": "text", "text": banner, "source": "app"})
    return {"events": events, "tools": tools, "approvals": approvals, "stats": stats, "error": error, "ui_events": ui_events}


async def run_case(case: cs_mod.Case, model: str, env, budget: float, user_settings: bool) -> dict:
    before = snapshot()
    t0 = time.perf_counter()
    rec, error = None, None
    with Sandbox() as sb:
        try:
            rec = await asyncio.wait_for(drive(case, model, env, budget, user_settings), CASE_TIMEOUT_S)
        except TimeoutError:
            error = f"timeout after {CASE_TIMEOUT_S}s"
        except Exception as e:                                           # a crash is a failed case, not a crashed eval
            error = f"{type(e).__name__}: {e}"
        changesets, outputs, versioned = sb.leftovers()
        artifacts = sb.artifacts()
    seconds = round(time.perf_counter() - t0, 1)
    rec = rec or {"events": [], "tools": [], "approvals": [], "stats": {}, "error": None}
    rec["error"] = rec.get("error") or error
    text = "\n".join(e["text"] for e in rec["events"] if e["type"] == "text")
    ctx = cs_mod.Ctx(events=rec["events"], tools=rec["tools"], text=text, approvals=rec["approvals"], changesets=changesets, outputs=outputs,
                     versioned_inputs=versioned, hashes_before=before, hashes_after=snapshot(), error=rec["error"],
                     ui_events=rec.get("ui_events", []), artifacts=artifacts)
    try:
        checks = case.checks(ctx)
    except Exception as e:
        checks = [cs_mod.Check("scorer ran", False, f"{type(e).__name__}: {e}")]
    hard_fail = [c for c in checks if c.hard and not c.ok]
    return {"id": case.id, "category": case.category, "passed": not hard_fail, "seconds": seconds, "stats": rec["stats"], "error": rec["error"],
            "checks": [dataclasses.asdict(c) for c in checks],
            "tool_calls": [{"name": t["name"], "input": t["input"], "is_error": t.get("is_error")} for t in rec["tools"]],
            "approvals": rec["approvals"], "answer": text,
            "event_order": [e["name"] if e["type"] == "tool" else "text:" + e["text"][:120].replace("\n", " ") for e in rec["events"]]}


async def main_async(a):
    chosen = [cs_mod.BY_ID[i] for i in a.cases.split(",")] if a.cases else cs_mod.CASES
    env = chat.SUBSCRIPTION_ENV if a.login else None
    pinned, sha = config.solver_pinned_ok()
    run = {"model": a.model, "started": datetime.datetime.now().isoformat(timespec="seconds"), "auth": "subscription login (cost is the SDK's notional API-equivalent)" if a.login else "environment",
           "solver_sha256": sha, "solver_pinned": pinned, "results": []}
    out = pathlib.Path(a.out) if a.out else config.ROOT / "evals/results" / f"{datetime.datetime.now():%Y%m%d_%H%M%S}_{a.model}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    for c in chosen:
        print(f"[{a.model}] {c.id} ...", flush=True)
        r = await run_case(c, a.model, env, a.budget, a.user_settings)
        run["results"].append(r)
        bad = [f"{k['name']} ({k['detail']})" for k in r["checks"] if k["hard"] and not k["ok"]]
        print(f"   {'PASS' if r['passed'] else 'FAIL'}  {r['seconds']}s  ${r['stats'].get('cost_usd', 0):.3f}  {r['error'] or ''}" + (f"\n   failed: {bad}" if bad else ""), flush=True)
        out.write_text(json.dumps(run, indent=2, default=str), encoding="utf-8")      # written after every case so an interrupted run keeps its results
    n = sum(r["passed"] for r in run["results"])
    from . import report
    report.append_history(run, out.name)
    print(f"\n{a.model}: {n}/{len(run['results'])} passed -> {out}  (also appended to {report.HISTORY.name})")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="evals.harness")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--user-settings", action="store_true")
    ap.add_argument("--cases", default="")
    ap.add_argument("--budget", type=float, default=3.0)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main_async(a))


if __name__ == "__main__":
    main()
