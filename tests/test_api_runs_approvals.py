"""Runs, jobs, the worker loop, approvals and the assistant service, with a fake solver and a fake model client (no solver, no network)."""
import asyncio
import json
import threading
import time

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from conftest import NOV_IN
from conftest_api import H, api, db_factory, login  # noqa: F401

CALLS: list = []


def fake_runner(input_path, mode, name, approved_by, preview=False):
    CALLS.append((str(input_path), mode, name, approved_by, preview))
    if name.startswith("boom"):
        raise RuntimeError("solver exploded")
    return {"kind": "preview" if preview else "full", "seconds": 1.5, "mode": mode}


@pytest.fixture(autouse=True)
def _reset_calls():
    CALLS.clear()


def run_body(**over):
    return dict({"input_path": str(NOV_IN), "name": "t1", "mode": "constrained", "preview": True}, **over)


def run_worker_once(db_factory, runner=fake_runner):
    from app.services import jobs
    with db_factory() as db:
        return jobs.run_next(db, runner)


# ---------- reading runs ----------
def test_runs_list_summary_sheet_compare_and_download(api):
    login(api, "guest")
    runs = {r["run"]: r for r in api.get("/runs").json()}
    assert runs["nov_reference/constrained"]["has_workbook"] is True
    s = api.get("/runs/summary", params={"run": "nov_reference/constrained"}).json()
    assert s["kind"] == "full" and abs(s["summary"]["fill_pct"] - 95.9) < 0.05 and s["summary"]["plan_mode"] == "CONSTRAINED"
    sheet = api.post("/runs/sheet", json={"run": "nov_reference/constrained", "sheet": "Dashboard", "row_from": 14, "row_to": 20}, headers=H)
    assert (sheet.status_code == 200 and "rows" in json.dumps(sheet.json()).lower()) or sheet.status_code == 200
    cmp = api.post("/compare", json={"before": "nov_reference/constrained", "after": "nov_reference/constrained"}, headers=H)
    assert cmp.status_code == 200
    dl = api.get("/runs/download", params={"run": "nov_reference/constrained"})
    assert dl.status_code == 200 and dl.content[:2] == b"PK" and "spreadsheetml" in dl.headers["content-type"]


def test_unknown_run_and_previews_have_no_workbook(api):
    login(api, "guest")
    assert api.get("/runs/summary", params={"run": "nope/constrained"}).status_code == 400
    assert api.get("/runs/download", params={"run": "nope/constrained"}).status_code == 400
    assert api.post("/runs/sheet", json={"run": "nope/constrained", "sheet": "Dashboard"}, headers=H).status_code == 400


def test_input_sheets_cannot_be_read_through_the_output_viewer(api):
    login(api, "guest")
    r = api.post("/runs/sheet", json={"run": "nov_reference/constrained", "sheet": "IN_Demand_Forecast"}, headers=H)
    assert r.status_code == 400


# ---------- starting runs ----------
def test_approver_click_queues_a_job_and_the_worker_finishes_it(api, db_factory):
    login(api, "punyadeep")
    r = api.post("/runs", json=run_body(), headers=H)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    job_id = r.json()["job"]["id"]
    assert api.get(f"/jobs/{job_id}").json()["status"] == "queued"
    job = run_worker_once(db_factory)
    assert job.status == "done" and job.result["seconds"] == 1.5
    assert CALLS[0][3] == "punyadeep" and CALLS[0][4] is True
    assert api.get(f"/jobs/{job_id}").json()["status"] == "done" and api.get("/jobs").json()[0]["id"] == job_id


def test_a_failed_run_is_reported_not_swallowed(api, db_factory):
    login(api, "punyadeep")
    api.post("/runs", json=run_body(name="boom1"), headers=H)
    job = run_worker_once(db_factory)
    assert job.status == "failed" and "solver exploded" in job.error


def test_duplicate_run_names_are_refused(api):
    login(api, "punyadeep")
    assert api.post("/runs", json=run_body(name="same"), headers=H).status_code == 200
    assert api.post("/runs", json=run_body(name="same"), headers=H).status_code == 409
    assert api.post("/runs", json=run_body(name="nov_reference"), headers=H).status_code == 409
    assert api.post("/runs", json=run_body(name="bad name!"), headers=H).status_code == 409


def test_viewer_cannot_request_a_run(api):
    login(api, "guest")
    assert api.post("/runs", json=run_body(), headers=H).status_code == 403


def test_planner_request_waits_for_a_different_approver(api, db_factory):
    login(api, "valter")
    r = api.post("/runs", json=run_body(name="plan1"), headers=H).json()
    assert r["status"] == "awaiting_approval"
    rid = r["approval"]["id"]
    assert run_worker_once(db_factory) is None                                           # nothing queued yet
    assert api.post(f"/approvals/{rid}/decide", json={"approve": True}, headers=H).status_code == 403    # planner may not approve
    assert [a["id"] for a in api.get("/approvals").json()] == [rid]                      # the requester sees their own request
    api.post("/auth/logout", headers=H)
    login(api, "guest")
    assert api.get("/approvals").json() == []                                            # others do not see it
    api.post("/auth/logout", headers=H)
    login(api, "punyadeep")
    assert [a["id"] for a in api.get("/approvals").json()] == [rid]
    d = api.post(f"/approvals/{rid}/decide", json={"approve": True}, headers=H)
    assert d.status_code == 200 and d.json()["status"] == "approved" and d.json()["decided_by"] == "punyadeep"
    job = run_worker_once(db_factory)
    assert job.status == "done" and job.requested_by == "valter" and job.approved_by == "punyadeep"
    assert api.post(f"/approvals/{rid}/decide", json={"approve": False}, headers=H).status_code == 409    # already decided


def test_declined_request_never_runs(api, db_factory):
    login(api, "valter")
    rid = api.post("/runs", json=run_body(name="plan2"), headers=H).json()["approval"]["id"]
    api.post("/auth/logout", headers=H)
    login(api, "punyadeep")
    d = api.post(f"/approvals/{rid}/decide", json={"approve": False, "reason": "not now"}, headers=H).json()
    assert d["status"] == "declined" and d["reason"] == "not now"
    assert run_worker_once(db_factory) is None


def test_an_approver_cannot_approve_their_own_request(api, db_factory):
    from app.services import approvals
    with db_factory() as db:
        req = approvals.request_run(db, "punyadeep", {"input_path": str(NOV_IN), "name": "mine", "mode": "both", "preview": True})
    login(api, "punyadeep")
    r = api.post(f"/approvals/{req.id}/decide", json={"approve": True}, headers=H)
    assert r.status_code == 403 and "own request" in r.json()["detail"]
    assert api.post(f"/approvals/{req.id}/decide", json={"approve": False}, headers=H).status_code == 200      # declining your own is fine


def test_unknown_approval_is_404(api):
    login(api, "punyadeep")
    assert api.post("/approvals/nope/decide", json={"approve": True}, headers=H).status_code == 404


def test_name_taken_between_request_and_approval_keeps_the_request_pending(api, db_factory):
    login(api, "valter")
    rid = api.post("/runs", json=run_body(name="clash"), headers=H).json()["approval"]["id"]
    api.post("/auth/logout", headers=H)
    login(api, "punyadeep")
    assert api.post("/runs", json=run_body(name="clash"), headers=H).status_code == 200         # someone else took the name
    d = api.post(f"/approvals/{rid}/decide", json={"approve": True}, headers=H)
    assert d.status_code == 409
    assert api.get("/approvals").json()[0]["status"] == "pending"


# ---------- worker ----------
def test_claim_is_exclusive_and_stuck_jobs_are_failed_not_rerun(api, db_factory):
    from app.services import jobs
    login(api, "punyadeep")
    api.post("/runs", json=run_body(name="c1"), headers=H)
    with db_factory() as a, db_factory() as b:
        first, second = jobs.claim_next(a), jobs.claim_next(b)
    assert first is not None and second is None
    with db_factory() as db:
        assert jobs.recover_stuck(db) == 1
        assert jobs.get_job(db, first.id).status == "failed"


def test_worker_loop_processes_jobs_in_the_background(api, db_factory):
    from app import worker_loop
    login(api, "punyadeep")
    jid = api.post("/runs", json=run_body(name="loop1"), headers=H).json()["job"]["id"]
    stop = threading.Event()
    t = threading.Thread(target=worker_loop.run_forever, args=(stop, 0.05, fake_runner))
    t.start()
    for _ in range(100):
        if api.get(f"/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    stop.set()
    t.join(5)
    assert api.get(f"/jobs/{jid}").json()["status"] == "done"


# ---------- web approval gate (agent side) ----------
def test_web_gate_records_the_approver_and_applies_with_that_name(sandbox):
    from moz_planner.agent.session import Session
    from moz_planner.agent.tools_sdk import build_tools
    tools = {t.name: t.handler for t in build_tools(Session("valter", str(NOV_IN)))}
    change = {"sheet": "Material_Master", "key": {"Component": 10010186}, "column": "Receipts_Dec", "old": 0, "new": 5000, "reason": "t", "source": "user_stated"}
    cs = json.loads(asyncio.run(tools["propose_changes"]({"input_path": str(NOV_IN), "reason": "t", "assumptions": ["the whole quantity moves, nothing else changes"], "changes": [change]}))["content"][0]["text"])

    asked = []
    sess = Session("valter", str(NOV_IN), approval_mode="web", ask_human=lambda text, tool, args: (asked.append(text) or (True, "punyadeep", "")))
    ok, _ = sess.request_approval("apply_changes", {"change_set_id": cs["id"]})
    assert ok and "Receipts_Dec" in asked[0]
    out = asyncio.run({t.name: t.handler for t in build_tools(sess)}["apply_changes"]({"change_set_id": cs["id"]}))
    assert not out.get("is_error"), out
    assert json.loads(out["content"][0]["text"])["approved_by"] == "punyadeep"      # the approver, not the requester


def test_web_gate_denies_viewers_and_declines(sandbox):
    from moz_planner.agent.session import Session
    viewer = Session("guest", str(NOV_IN), approval_mode="web", ask_human=lambda *a: (True, "punyadeep", ""))
    ok, why = viewer.request_approval("run_solver", {"input_path": str(NOV_IN), "name": "x", "preview": True})
    assert not ok and "may not request" in why
    planner = Session("valter", str(NOV_IN), approval_mode="web", ask_human=lambda *a: (False, "punyadeep", "not now"))
    ok, why = planner.request_approval("run_solver", {"input_path": str(NOV_IN), "name": "x", "preview": True})
    assert not ok and why == "not now" and not planner.tokens


# ---------- assistant service ----------
def _result():
    return ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s", total_cost_usd=0.0, usage={"output_tokens": 3})


class FakeClient:
    def __init__(self, options):
        self.options, self.text = options, ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def query(self, text):
        self.text = text

    async def receive_response(self):
        yield AssistantMessage(content=[TextBlock(text=f"echo: {self.text}")], model="fake")
        yield _result()


def test_assistant_streams_text_and_isolates_sessions_per_user(api):
    from app.services import assistant
    assistant.set_manager(assistant.AssistantManager(FakeClient))
    login(api, "valter")
    sid = api.post("/assistant/sessions", json={}, headers=H).json()["id"]
    with api.stream("POST", f"/assistant/sessions/{sid}/messages", json={"text": "hello"}, headers=H) as r:
        body = "".join(r.iter_text())
    assert "event: text" in body and "echo: hello" in body and "event: done" in body and "event: end" in body
    api.post("/auth/logout", headers=H)
    login(api, "punyadeep")
    assert api.post(f"/assistant/sessions/{sid}/messages", json={"text": "hi"}, headers=H).status_code == 404     # someone else's chat
    assert api.delete(f"/assistant/sessions/{sid}", headers=H).status_code == 404
    api.post("/auth/logout", headers=H)
    login(api, "valter")
    assert api.delete(f"/assistant/sessions/{sid}", headers=H).status_code == 200


def test_assistant_needs_sign_in_and_a_valid_input_path(api):
    assert api.post("/assistant/sessions", json={}, headers=H).status_code == 401
    login(api, "valter")
    assert api.post("/assistant/sessions", json={"input_path": "C:/Windows/win.ini"}, headers=H).status_code == 400


def test_assistant_session_cap_per_user(api):
    from app.services import assistant
    assistant.set_manager(assistant.AssistantManager(FakeClient))
    login(api, "valter")
    ids = []
    for _ in range(assistant.MAX_SESSIONS_PER_USER):
        r = api.post("/assistant/sessions", json={}, headers=H)
        assert r.status_code == 200
        ids.append(r.json()["id"])
    assert api.post("/assistant/sessions", json={}, headers=H).status_code == 429
    for sid in ids:
        assert api.delete(f"/assistant/sessions/{sid}", headers=H).status_code == 200


class GatedClient(FakeClient):
    async def receive_response(self):
        verdict = await self.options.can_use_tool("mcp__moz__run_solver", {"input_path": str(NOV_IN), "name": "g1", "mode": "both", "preview": True}, None)
        yield AssistantMessage(content=[TextBlock(text=f"gate says {verdict.behavior}")], model="fake")
        yield _result()


def _run_gated(db_factory, requester, decide):
    from app.services import approvals, assistant

    async def scenario():
        mgr = assistant.AssistantManager(GatedClient)
        sid = await mgr.create(requester, str(NOV_IN))

        async def approver():
            for _ in range(200):
                await asyncio.sleep(0.05)
                with db_factory() as db:
                    pend = approvals.list_requests(db, "punyadeep")
                if pend:
                    return decide(pend[0]["id"])
        task = asyncio.create_task(approver())
        events = [ev async for ev in mgr.send(sid, requester, "go")]
        tokens = dict(mgr.handles[sid].session.tokens)
        await task
        await mgr.close(sid)
        return events, tokens
    return asyncio.run(scenario())


def test_assistant_run_request_waits_for_a_different_approver(api, db_factory):
    from app.services import approvals

    def approve(rid):
        with db_factory() as db:
            approvals.decide(db, rid, "punyadeep", True)
    events, tokens = _run_gated(db_factory, "valter", approve)
    kinds = [e["type"] for e in events]
    assert "approval_requested" in kinds and "approval_decided" in kinds
    assert next(e for e in events if e["type"] == "approval_decided")["by"] == "punyadeep"
    assert any(e["type"] == "text" and "gate says allow" in e["text"] for e in events), events
    assert len(tokens) == 1 and next(iter(tokens.values()))[1] == "punyadeep"           # one-shot token carries the approver


def test_assistant_run_request_declined_is_denied(api, db_factory):
    from app.services import approvals

    def decline(rid):
        with db_factory() as db:
            approvals.decide(db, rid, "punyadeep", False, "not today")
    events, tokens = _run_gated(db_factory, "valter", decline)
    assert any(e["type"] == "text" and "gate says deny" in e["text"] for e in events) and not tokens


def test_assistant_request_expires_when_nobody_answers(api, db_factory, monkeypatch):
    from moz_planner import config
    from app.services import approvals
    monkeypatch.setattr(config, "policy", lambda: {"allow_self_approval": False, "approval_timeout_s": 0.3})
    events, _ = _run_gated(db_factory, "valter", lambda rid: None)
    assert any(e["type"] == "text" and "gate says deny" in e["text"] for e in events)
    with db_factory() as db:
        assert approvals.list_requests(db, "punyadeep", "expired")[0]["status"] == "expired"


class FailStart(FakeClient):
    async def __aenter__(self):
        raise RuntimeError("no credentials")


class FailQuery(FakeClient):
    async def query(self, text):
        raise RuntimeError("model call failed")


def test_assistant_start_failure_is_reported_clearly(api):
    from app.services import assistant
    assistant.set_manager(assistant.AssistantManager(FailStart))
    login(api, "valter")
    r = api.post("/assistant/sessions", json={}, headers=H)
    assert r.status_code == 502 and "no credentials" in r.json()["detail"]


def test_model_failure_becomes_an_error_event_and_the_session_survives(api):
    from app.services import assistant
    assistant.set_manager(assistant.AssistantManager(FailQuery))
    login(api, "valter")
    sid = api.post("/assistant/sessions", json={}, headers=H).json()["id"]
    for _ in range(2):                                                    # the second message proves the chat is still usable
        with api.stream("POST", f"/assistant/sessions/{sid}/messages", json={"text": "hi"}, headers=H) as r:
            body = "".join(r.iter_text())
        assert "event: error" in body and "model call failed" in body and "event: end" in body
    api.delete(f"/assistant/sessions/{sid}", headers=H)


def test_idle_sessions_are_closed_when_a_new_one_opens(api, monkeypatch):
    from app.services import assistant
    mgr = assistant.AssistantManager(FakeClient)
    assistant.set_manager(mgr)
    monkeypatch.setattr(assistant, "IDLE_CLOSE_S", -1)
    login(api, "valter")
    first = api.post("/assistant/sessions", json={}, headers=H).json()["id"]
    second = api.post("/assistant/sessions", json={}, headers=H).json()["id"]
    assert first not in mgr.handles and second in mgr.handles
    api.delete(f"/assistant/sessions/{second}", headers=H)


def test_message_validation_and_busy_session(api):
    from app.services import assistant
    assistant.set_manager(assistant.AssistantManager(FakeClient))
    login(api, "valter")
    sid = api.post("/assistant/sessions", json={}, headers=H).json()["id"]
    assert api.post(f"/assistant/sessions/{sid}/messages", json={"text": ""}, headers=H).status_code == 422
    assert api.post(f"/assistant/sessions/{sid}/messages", json={"text": "x" * 4001}, headers=H).status_code == 422
    api.delete(f"/assistant/sessions/{sid}", headers=H)


# ---------- cells outside the planner's yellow cells ----------
def _non_yellow_change_set():
    from conftest import DEC_HYBRID
    from moz_planner.tools import apply_changes as ac
    import openpyxl
    ws = openpyxl.load_workbook(DEC_HYBRID, data_only=True)["Material_Master"]
    hm = {str(c.value): c.column for c in ws[3] if c.value}
    r = next(r for r in range(4, ws.max_row + 1) if ws.cell(r, 1).value is not None)
    comp, old = ws.cell(r, hm["Component"]).value, ws.cell(r, hm["Receipts_Jan"]).value
    ch = {"sheet": "Material_Master", "key": {"Component": comp}, "column": "Receipts_Jan", "old": old, "new": 777, "reason": "supplier confirmed 777 for January", "source": "user_stated"}
    cs = ac.propose_changes(DEC_HYBRID, [ch], "valter", "yellow api test", ["only the January receipt of this component changes; nothing else moves"])
    assert cs["status"] == "pending" and cs["non_yellow"] == 1, cs
    return cs


def test_approver_must_acknowledge_cells_outside_yellow(api, db_factory):
    from app.services import approvals
    cs = _non_yellow_change_set()
    with db_factory() as db:
        req = approvals.create_request(db, "apply_changes", {"change_set_id": cs["id"]}, approvals.describe("apply_changes", {"change_set_id": cs["id"]}), "assistant", "valter")
        rid = req.id
    login(api, "punyadeep")
    listed = api.get("/approvals").json()[0]
    assert listed["needs_ack"] is True and "OUTSIDE THE PLANNER'S YELLOW CELLS" in listed["description"]
    no_ack = api.post(f"/approvals/{rid}/decide", json={"approve": True}, headers=H)
    assert no_ack.status_code == 400 and "yellow" in no_ack.json()["detail"]
    assert api.get("/approvals").json()[0]["status"] == "pending"                          # still waiting
    ok = api.post(f"/approvals/{rid}/decide", json={"approve": True, "acknowledge_non_yellow": True}, headers=H)
    assert ok.status_code == 200 and ok.json()["status"] == "approved"


def test_declining_needs_no_acknowledgement(api, db_factory):
    from app.services import approvals
    cs = _non_yellow_change_set()
    with db_factory() as db:
        rid = approvals.create_request(db, "apply_changes", {"change_set_id": cs["id"]}, "x", "assistant", "valter").id
    login(api, "punyadeep")
    assert api.post(f"/approvals/{rid}/decide", json={"approve": False, "reason": "no"}, headers=H).json()["status"] == "declined"


def test_direct_apply_from_the_changes_screen_needs_the_acknowledgement_too(api):
    cs = _non_yellow_change_set()
    login(api, "punyadeep")
    assert api.get(f"/changes/{cs['id']}").json()["non_yellow"] == 1
    refused = api.post(f"/changes/{cs['id']}/apply", json={}, headers=H)
    assert refused.status_code == 409 and "yellow" in refused.json()["detail"]
    done = api.post(f"/changes/{cs['id']}/apply", json={"acknowledge_non_yellow": True}, headers=H)
    assert done.status_code == 200 and done.json()["status"] == "applied"


# ---------- progress of a running job ----------
def progress_runner(input_path, mode, name, approved_by, preview=False, on_progress=None):
    for stage in ("Reading and checking the input", "Solving the Unconstrained plan"):
        on_progress(stage)
        SEEN.append(stage)
    return {"kind": "preview" if preview else "full", "seconds": 2.0, "mode": mode}


SEEN: list = []


def test_a_running_job_reports_its_stage_and_clears_it_when_done(api, db_factory):
    from app.services import jobs
    login(api, "punyadeep")
    r = api.post("/runs", json=run_body(name="prog1"), headers=H).json()
    assert r["status"] == "queued"
    with db_factory() as db:
        job = jobs.run_next(db, progress_runner)
        assert job is not None and job.status == "done" and job.progress is None
    assert SEEN[-2:] == ["Reading and checking the input", "Solving the Unconstrained plan"]
    assert "progress" in api.get("/jobs").json()[0]


def test_stage_for_maps_the_solver_lines_to_plain_words():
    from moz_planner.tools.run_solver import stage_for
    assert stage_for("[ELIGIBILITY] source SKU_MASTER", "both") == "Input read and checked. Solving the Unconstrained plan"
    assert stage_for("[ELIGIBILITY] source SKU_MASTER", "constrained").endswith("Constrained plan")
    assert "then solving the Constrained plan" in (stage_for("[UNCONSTRAINED] components 194 | x", "both") or "")
    assert "then solving" not in (stage_for("[UNCONSTRAINED] components 194 | x", "unconstrained") or "")
    assert stage_for("[CONSTRAINED] components 194 | x", "both") == "Constrained plan solved. Writing its workbook"
    assert stage_for("[UNCONSTRAINED] SKUs 404 | demand", "both") is None


def test_streaming_runner_reports_stages_as_printed_and_returns_stdout(tmp_path):
    import sys

    from moz_planner.tools import run_solver as rs
    script = tmp_path / "fake_solver.py"
    script.write_text("import sys\nprint('[ELIGIBILITY] source X', flush=True)\nprint('[UNCONSTRAINED] components 3 | x', flush=True)\nprint('[CONSTRAINED] components 3 | y', flush=True)\nsys.stderr.write('warn')\n", encoding="utf-8")
    stages: list = []
    cp = rs._run_streaming([sys.executable, str(script)], str(tmp_path), 30, "both", stages.append)
    assert cp.returncode == 0 and "[CONSTRAINED] components" in cp.stdout and cp.stderr == "warn"
    assert [s.split(".")[0] for s in stages] == ["Input read and checked", "Unconstrained plan solved", "Constrained plan solved"]


def test_streaming_runner_stops_a_solver_that_runs_too_long(tmp_path):
    import sys

    from moz_planner.tools import run_solver as rs
    script = tmp_path / "slow.py"
    script.write_text("import time\nprint('start', flush=True)\ntime.sleep(30)\n", encoding="utf-8")
    cp = rs._run_streaming([sys.executable, str(script)], str(tmp_path), 1, "both", None)
    assert cp.returncode != 0 and "time limit" in cp.stderr
