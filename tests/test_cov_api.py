"""API services and routers: sessions, uploads, change-set results, approvals, jobs races, the assistant manager's edge cases, app start-up options."""
import asyncio
import datetime
import io
import json
import threading
import time
import types
import zipfile

import openpyxl
import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, ToolUseBlock
from sqlalchemy import update

from conftest import NOV_IN, REF_CO
from conftest_api import H, api, as_valter, db_factory, login  # noqa: F401
from cov_helpers import base, write
from moz_planner import config
from moz_planner.tools import apply_changes as ac


# ---------- security ----------
def test_verify_password_rejects_malformed_hashes():
    from app.core.security import hash_password, verify_password
    assert verify_password("x", "not-a-hash") is False and verify_password("x", "scrypt$zz$00") is False
    h = hash_password("pw")
    assert verify_password("pw", h) and not verify_password("other", h)


def test_unknown_expired_and_revoked_sessions_are_401(api, db_factory):
    from app.models import AuthSession
    api.cookies.set("moz_session", "garbage")
    assert api.get("/auth/me").status_code == 401
    api.cookies.clear()
    login(api, "valter")
    assert api.get("/auth/me").status_code == 200
    with db_factory() as db:
        db.execute(update(AuthSession).values(expires=datetime.datetime(2000, 1, 1)))
        db.commit()
    assert api.get("/auth/me").status_code == 401


# ---------- auth service ----------
def test_rate_limit_window_expires_and_logout_edge_cases(api, db_factory, monkeypatch):
    from app.services import auth
    with db_factory() as db:
        for _ in range(auth.MAX_FAILS):
            with pytest.raises(auth.LoginError):
                auth.login(db, "valter", "bad", "1.1.1.1")
        with pytest.raises(auth.TooManyAttempts):
            auth.login(db, "valter", "bad", "1.1.1.1")
        monkeypatch.setattr(auth, "WINDOW_S", -1)                       # every earlier failure is now outside the window
        with pytest.raises(auth.LoginError):
            auth.login(db, "valter", "bad", "1.1.1.1")
        auth.logout(db, None)
        auth.logout(db, "no-such-token")


def test_dev_and_demo_user_seeding(api, db_factory, tmp_path, monkeypatch):
    from app.models import User
    from app.services import auth
    p = tmp_path / "dev_users.json"
    assert auth.ensure_dev_users_file(p) == p and len(json.loads(p.read_text(encoding="utf-8"))["users"]) == 3
    with db_factory() as db:
        assert auth.seed_users(db, p) == []                                   # the api fixture already seeded valter/punyadeep/guest
        db.query(User).filter(User.username == "guest").delete()
        db.commit()
        assert auth.seed_users(db, p) == ["guest"]
        monkeypatch.delenv("MOZ_COOKIE_SECURE", raising=False)
        assert auth.seed_demo_users(db) == ["demo_planner", "demo_approver"] and auth.seed_demo_users(db) == []
        monkeypatch.setenv("MOZ_COOKIE_SECURE", "1")
        with pytest.raises(RuntimeError, match="local demos only"):
            auth.seed_demo_users(db)


# ---------- app start-up options ----------
def test_demo_login_inline_worker_and_cors_options(tmp_path, sandbox, monkeypatch):
    monkeypatch.setenv("MOZ_DB_URL", f"sqlite:///{(tmp_path / 'o.db').as_posix()}")
    monkeypatch.setenv("MOZ_DEMO_LOGIN", "1")
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MOZ_INLINE_WORKER", "1")
    monkeypatch.setenv("MOZ_CORS_ORIGINS", "http://localhost:5173")
    monkeypatch.delenv("MOZ_COOKIE_SECURE", raising=False)
    from fastapi.testclient import TestClient

    from app.db import reset_engine
    from app.main import create_app
    reset_engine()
    try:
        with TestClient(create_app()) as c:
            r = c.post("/auth/login", json={"username": "demo_approver", "password": "moz-demo-2026"}, headers=H)
            assert r.status_code == 200 and r.json()["role"] == "approver"
            pre = c.options("/runs", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
            assert pre.headers.get("access-control-allow-origin") == "http://localhost:5173"
            assert any(t.name == "inline-worker" for t in threading.enumerate())
        time.sleep(0.3)
    finally:
        reset_engine()


def test_worker_thread_starts_and_stops(api):
    from app import worker_loop
    t, stop = worker_loop.start_thread(0.02)
    assert t.is_alive()
    stop.set()
    t.join(5)
    assert not t.is_alive()


# ---------- jobs ----------
def _params(name="j1", **kw):
    return dict({"input_path": str(NOV_IN), "name": name, "mode": "both", "preview": True}, **kw)


def test_bad_mode_is_refused_and_a_stolen_claim_moves_on_to_the_next_job(api, db_factory):
    from app.models import Job
    from app.services import jobs
    with db_factory() as db:
        with pytest.raises(jobs.JobRefused, match="mode must be"):
            jobs.check_params(db, _params(mode="fast"))
        a = jobs.enqueue(db, _params("ja"), "valter", "punyadeep")
        jobs.enqueue(db, _params("jb"), "valter", "punyadeep")

        class Racy:
            done = False

            def __getattr__(self, n):
                return getattr(db, n)

            def execute(self, stmt, *args, **kw):
                if getattr(stmt, "is_update", False) and not Racy.done:
                    Racy.done = True
                    with db_factory() as other:
                        other.execute(update(Job).where(Job.id == a.id).values(status="running"))
                        other.commit()
                return db.execute(stmt, *args, **kw)
        got = jobs.claim_next(Racy())
        assert got is not None and got.params["name"] == "jb"


# ---------- approvals ----------
def test_approval_edge_cases(api, db_factory):
    from app.models import ApprovalRequest
    from app.services import approvals
    with db_factory() as db:
        with pytest.raises(approvals.ApprovalError, match="unknown approval kind"):
            approvals.create_request(db, "delete_all", {}, "x", "ui", "valter")
        r = approvals.create_request(db, "apply_changes", {"change_set_id": "missing"}, "x", "ui", "valter")
        assert approvals.non_yellow_count(r) == 0 and approvals.as_dict(r)["needs_ack"] is False
        approvals.decide(db, r.id, "punyadeep", False, "no")
        assert [x["id"] for x in approvals.list_requests(db, "punyadeep", None)] == [r.id]
        assert approvals.list_requests(db, "punyadeep") == []
        assert db.get(ApprovalRequest, r.id).status == "declined"


def test_approvals_endpoint_with_empty_status_lists_every_status(as_valter):
    assert as_valter.get("/approvals", params={"status": ""}).status_code == 200


# ---------- runs service with a preview run on disk ----------
def _preview_manifest(name, input_path, summary, mode="constrained"):
    d = config.OUTPUTS_DIR / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest_preview.json").write_text(json.dumps({"name": name, "input": str(input_path), "seconds": 1.0, "summaries": {mode: summary}, "outputs": {}}), encoding="utf-8")


PREVIEW = {"source": "preview", "plan_mode": "CONSTRAINED", "fill_pct": 90.0, "demand_total": 100.0, "production_total": 90.0, "shortfall_total": 10.0, "overtime_person_hours": None,
           "lost_by_cause": None, "additional_mp_peak": {}, "horizon": ["Dec"], "by_month": {"Dec": {"lost": 10.0, "production": 90.0}}, "skus_at_zero_days": {"Dec": 1}, "checks": None}


def test_runs_service_on_a_preview_run(api):
    from moz_planner.agent.session import GateError
    from app.services import runs
    _preview_manifest("pv", NOV_IN, PREVIEW)
    s = runs.run_summary("pv[preview]/constrained")
    assert s["kind"] == "preview" and s["summary"]["fill_pct"] == 90.0 and "Preview run" in s["note"]
    with pytest.raises(GateError, match="preview"):
        runs.run_sheet("pv[preview]/constrained", "Dashboard")
    with pytest.raises(GateError, match="preview"):
        runs.workbook_path("pv[preview]/constrained")
    assert runs.compare("pv[preview]/constrained", "pv[preview]/constrained")["fill_pct"]["delta_points"] == 0


# ---------- change results ----------
def _applied(tmp_path):
    wb = write(tmp_path, base())
    ch = {"sheet": "Material_Master", "key": {"Component": 7001}, "column": "Lead_Time_Days", "old": 30, "new": 45, "reason": "supplier says 45 days", "source": "user_stated"}
    cs = ac.propose_changes(wb, [ch], "valter", "lt")
    return wb, cs, ac.apply_changes(cs["id"], "punyadeep")


def test_change_result_states(api, tmp_path):
    from app.services import changes
    assert changes.result("nope") is None and changes.list_changes() == []
    wb, cs, _ = _applied(tmp_path)
    other = ac.propose_changes(wb, [dict(cs["diff"][0], new=50, old=30)], "valter", "again")
    assert changes.result(other["id"])["state"] == "not_applied"
    done = changes.get_change(cs["id"])
    assert changes.result(cs["id"])["state"] == "no_runs"
    _preview_manifest("before_p", wb, PREVIEW)
    r = changes.result(cs["id"])
    assert r["state"] == "one_side" and r["missing"] == [{"mode": "constrained", "needs": "new version"}]
    _preview_manifest("after_p", done["output_path"], dict(PREVIEW, fill_pct=92.0))
    r = changes.result(cs["id"])
    assert r["state"] == "ready" and r["pairs"][0]["compare"]["fill_pct"]["delta_points"] == 2.0 and "after_bottlenecks" not in r["pairs"][0]
    assert changes.result(cs["id"])["missing"] == []
    # a missing 'after' only
    _preview_manifest("only_after", done["output_path"], PREVIEW, mode="unconstrained")
    assert {m["needs"] for m in changes.result(cs["id"])["missing"]} == {"original input"}


def test_change_result_with_full_runs_lists_bottlenecks(api, tmp_path):
    from app.services import changes
    wb, cs, _ = _applied(tmp_path)
    out = changes.get_change(cs["id"])["output_path"]
    for name, inp in (("full_a", wb), ("full_b", out)):
        d = config.OUTPUTS_DIR / name
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"name": name, "input": str(inp), "seconds": 1, "summaries": {"constrained": {}}, "outputs": {"constrained": str(REF_CO)}}), encoding="utf-8")
    r = changes.result(cs["id"])
    assert r["state"] == "ready" and r["pairs"][0]["after_kind"] == "full" and len(r["pairs"][0]["after_bottlenecks"]) == 5


def test_change_endpoints_result_unknown_and_reject_rules(api, tmp_path):
    from app.services import changes
    wb, cs, _ = _applied(tmp_path)
    login(api, "punyadeep")
    assert api.get("/changes/nope/result").status_code == 404 and api.get("/changes/nope").status_code == 404
    assert api.get(f"/changes/{cs['id']}/result").json()["state"] == "no_runs"
    assert api.post("/changes/nope/reject", json={"why": "because"}, headers=H).status_code == 409
    assert api.post(f"/changes/{cs['id']}/reject", json={"why": "because"}, headers=H).status_code == 409        # already applied
    with pytest.raises(ac.Refused, match="may not reject"):
        changes.reject(cs["id"], "valter", "no")
    assert api.get("/jobs/nope").status_code == 404
    assert api.get("/policy").json()["approval_timeout_s"] == config.policy()["approval_timeout_s"]
    assert api.get("/inputs/validate", params={"path": str(NOV_IN)}).status_code == 200


# ---------- uploads ----------
def _xlsx_bytes(tmp_path):
    return open(write(tmp_path, base()), "rb").read()


def test_upload_rules(api, tmp_path, monkeypatch):
    from app.services import inputs
    good = _xlsx_bytes(tmp_path)
    first = inputs.save_upload(good, "My Input!.xlsx", "valter")
    second = inputs.save_upload(good, "My Input!.xlsx", "valter")
    assert first["path"].endswith("My_Input.xlsx") and second["path"].endswith("My_Input_2.xlsx") and first["validation"]["ok"] is True
    assert {i["origin"] for i in inputs.list_inputs() if "My_Input" in i["name"]} == {"upload"}
    for data, name, msg in ((good, "x.csv", "only .xlsx"), (b"plain text", "x.xlsx", "not an Excel workbook")):
        with pytest.raises(inputs.UploadRefused, match=msg):
            inputs.save_upload(data, name, "valter")
    wbk = openpyxl.Workbook()
    p = tmp_path / "other.xlsx"
    wbk.save(p)
    with pytest.raises(inputs.UploadRefused, match="not a MOZ/RSA input workbook"):
        inputs.save_upload(p.read_bytes(), "other.xlsx", "valter")
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.bin", b"\0" * 60_000_000)
    with pytest.raises(inputs.UploadRefused, match="unreasonable size"):
        inputs.save_upload(bomb.getvalue(), "bomb.xlsx", "valter")
    monkeypatch.setattr(inputs, "get_settings", lambda: types.SimpleNamespace(max_upload_mb=0))
    with pytest.raises(inputs.UploadRefused, match="larger than 0 MB"):
        inputs.save_upload(good, "big.xlsx", "valter")


# ---------- assistant manager ----------
def _result(**kw):
    d = dict(subtype="success", duration_ms=1, duration_api_ms=1, is_error=True, num_turns=2, session_id="s", total_cost_usd=0.1, usage=None, errors=["boom"])
    d.update(kw)
    return ResultMessage(**d)


def test_events_from_tools_and_error_results():
    from app.services import assistant
    ev = assistant.events_from(AssistantMessage(content=[TextBlock(text=" "), ToolUseBlock(id="1", name="mcp__moz__x", input={"k": "v" * 300})], model="m"))
    assert len(ev) == 1 and ev[0]["name"] == "x" and ev[0]["input"].endswith("...")
    done = assistant.events_from(_result())[0]
    assert done == {"type": "done", "turns": 2, "cost_usd": 0.1, "is_error": True, "error": ["boom"], "output_tokens": None}
    assert assistant.events_from(object()) == []


class Quiet:
    def __init__(self, options):
        self.options = options

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def query(self, t):
        pass

    async def receive_response(self):
        yield _result(is_error=False, errors=None)


def test_manager_start_timeout_close_unknown_emit_and_enqueue(api):
    from app.services import assistant

    class Hang(Quiet):
        async def __aenter__(self):
            await asyncio.sleep(30)

    async def scenario():
        mgr = assistant.AssistantManager(Hang)
        old = assistant.START_TIMEOUT_S
        assistant.START_TIMEOUT_S = 0.05
        try:
            with pytest.raises(assistant.AssistantError) as e:
                await mgr.create("valter", str(NOV_IN))
            assert e.value.status == 504 and not mgr.handles
        finally:
            assistant.START_TIMEOUT_S = old
        await mgr.close("nope")
        ok = assistant.AssistantManager(Quiet)
        sid = await ok.create("valter", str(NOV_IN))
        h = ok.handles[sid]
        ok._emit(h, {"type": "x"})                                             # no message in flight: nothing happens
        got = await asyncio.to_thread(ok._enqueue, h, _params("enq1"), "punyadeep")
        assert got["queued"] is True and got["job_id"]
        h.busy = True
        with pytest.raises(assistant.AssistantError, match="still answering"):
            async for _ in ok.send(sid, "valter", "hi"):
                pass
        h.busy = False
        await ok.close_all()
    asyncio.run(scenario())


def test_busy_session_reports_an_error_event_over_http(api):
    from app.services import assistant
    mgr = assistant.AssistantManager(Quiet)
    assistant.set_manager(mgr)
    login(api, "valter")
    sid = api.post("/assistant/sessions", json={}, headers=H).json()["id"]
    mgr.handles[sid].busy = True
    with api.stream("POST", f"/assistant/sessions/{sid}/messages", json={"text": "hi"}, headers=H) as r:
        body = "".join(r.iter_text())
    assert "event: error" in body and "still answering" in body and "event: end" in body
    mgr.handles[sid].busy = False
    api.delete(f"/assistant/sessions/{sid}", headers=H)


def test_a_client_that_fails_on_exit_is_recorded_as_failed(api):
    from app.services import assistant

    class BadExit(Quiet):
        async def __aexit__(self, *a):
            raise RuntimeError("exit failed")

    async def scenario():
        mgr = assistant.AssistantManager(BadExit)
        sid = await mgr.create("valter", str(NOV_IN))
        h = mgr.handles[sid]
        events = [e async for e in mgr.send(sid, "valter", "hi")]
        assert events[-1]["type"] == "done"
        await mgr.close(sid)
        assert h.failed == "RuntimeError: exit failed"
        assert h.out.get_nowait()["message"] == "RuntimeError: exit failed"
    asyncio.run(scenario())


def test_a_zip_that_is_not_a_workbook_is_refused_cleanly(api):
    from app.services import inputs
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(inputs.UploadRefused, match="cannot read the workbook"):
        inputs.save_upload(buf.getvalue(), "z.xlsx", "valter")
