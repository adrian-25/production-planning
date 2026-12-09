"""Sign-in, cookies, CSRF, role gating and the requester != approver rule, through the HTTP API."""
import io

import openpyxl

from conftest import NOV_IN, REF_CO
from conftest_api import H, api, dev_passwords, login  # noqa: F401

CHANGE = {"sheet": "Material_Master", "key": {"Component": 10010186}, "column": "Receipts_Dec", "old": 0, "new": 5000,
          "reason": "supplier confirmed", "source": "user_stated"}


def propose(client, input_path=None, **over):
    body = {"input_path": input_path or str(NOV_IN), "reason": "test change", "changes": [dict(CHANGE, **over)]}
    return client.post("/changes", json=body, headers=H)


def test_health_is_public_and_reports_solver_pin(api):
    r = api.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "version": "0.1.0", "database": "ok", "solver_pinned": True}


def test_everything_else_needs_sign_in(api):
    for path in ("/inputs", "/runs", "/changes", "/approvals", "/audit", "/jobs", "/policy"):
        assert api.get(path).status_code == 401, path


def test_login_sets_httponly_strict_cookie_and_me_works(api):
    r = api.post("/auth/login", json={"username": "valter", "password": dev_passwords()["valter"]}, headers=H)
    assert r.status_code == 200 and r.json()["role"] == "planner"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert api.get("/auth/me").json()["username"] == "valter"
    assert "propose_changes" in api.get("/auth/me").json()["permissions"] and "apply_changes" not in api.get("/auth/me").json()["permissions"]


def test_wrong_password_and_unknown_user_look_the_same(api):
    a = api.post("/auth/login", json={"username": "valter", "password": "nope"}, headers=H)
    b = api.post("/auth/login", json={"username": "nobody", "password": "nope"}, headers=H)
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_login_is_rate_limited(api):
    for _ in range(5):
        assert api.post("/auth/login", json={"username": "valter", "password": "x"}, headers=H).status_code == 401
    assert api.post("/auth/login", json={"username": "valter", "password": dev_passwords()["valter"]}, headers=H).status_code == 429


def test_logout_revokes_the_session(api):
    login(api, "valter")
    assert api.post("/auth/logout", headers=H).status_code == 200
    assert api.get("/auth/me").status_code == 401


def test_post_without_csrf_header_is_refused(api):
    login(api, "valter")
    assert api.post("/changes", json={}).status_code == 403
    assert api.post("/auth/logout").status_code == 403


def test_viewer_can_read_but_not_upload_or_propose(api):
    login(api, "guest")
    assert api.get("/auth/me").json()["role"] == "viewer"
    assert api.get("/runs").status_code == 200
    assert api.post("/inputs", files={"file": ("a.xlsx", b"x")}, headers=H).status_code == 403
    assert propose(api).status_code == 403


def test_planner_proposes_but_cannot_apply_or_run(api):
    login(api, "valter")
    r = propose(api, new=5000)
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert api.post(f"/changes/{r.json()['id']}/apply", headers=H).status_code == 403
    assert api.post(f"/changes/{r.json()['id']}/reject", json={"why": "no"}, headers=H).status_code == 403


def test_requester_cannot_approve_own_change_but_another_approver_can(api):
    login(api, "punyadeep")
    cs = propose(api).json()                           # the approver proposes ...
    r = api.post(f"/changes/{cs['id']}/apply", headers=H)       # ... and tries to apply it himself
    assert r.status_code == 409 and "requested it" in r.json()["detail"]
    api.post("/auth/logout", headers=H)
    login(api, "valter")
    cs2 = propose(api, new=6000).json()
    api.post("/auth/logout", headers=H)
    login(api, "punyadeep")
    done = api.post(f"/changes/{cs2['id']}/apply", headers=H)
    assert done.status_code == 200 and done.json()["status"] == "applied" and done.json()["approved_by"] == "punyadeep"
    assert api.get(f"/changes/{cs2['id']}").json()["status"] == "applied"
    assert any(c["id"] == cs2["id"] for c in api.get("/changes").json())


def test_approver_can_reject_a_change(api):
    login(api, "valter")
    cs = propose(api).json()
    api.post("/auth/logout", headers=H)
    login(api, "punyadeep")
    r = api.post(f"/changes/{cs['id']}/reject", json={"why": "not confirmed"}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "rejected_by_human"
    assert api.post(f"/changes/{cs['id']}/reject", json={"why": "again"}, headers=H).status_code == 409      # no longer pending


def test_model_estimates_and_non_allowlisted_cells_are_refused(api):
    login(api, "valter")
    assert propose(api, source="model_estimate").status_code == 422                     # not an allowed source value
    r = propose(api, sheet="Executive_Summary", key={"Parameter": "Fill rate"}, column="Value", old=95.9, new=99, reason="fill edit")
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["diff"] == []


def test_upload_accepts_an_input_workbook_and_lists_it(api):
    login(api, "valter")
    data = NOV_IN.read_bytes()
    r = api.post("/inputs", files={"file": ("My Nov input.xlsx", data)}, headers=H)
    assert r.status_code == 200, r.text
    path = r.json()["path"]
    assert path.endswith("My_Nov_input.xlsx") and r.json()["validation"]["ok"] is True
    assert any(i["path"] == path and i["origin"] == "upload" for i in api.get("/inputs").json())
    assert api.get("/inputs/inspect", params={"path": path}).status_code == 200


def test_upload_refuses_wrong_type_non_input_and_corrupt_files(api):
    login(api, "valter")
    assert api.post("/inputs", files={"file": ("a.csv", b"1,2")}, headers=H).status_code == 400
    assert api.post("/inputs", files={"file": ("a.xlsx", b"not a zip")}, headers=H).status_code == 400
    buf = io.BytesIO()
    openpyxl.Workbook().save(buf)
    r = api.post("/inputs", files={"file": ("blank.xlsx", buf.getvalue())}, headers=H)
    assert r.status_code == 400 and "not a MOZ/RSA input workbook" in r.json()["detail"]


def test_paths_outside_the_project_folders_are_refused(api):
    login(api, "valter")
    for bad in ("C:/Windows/win.ini", "../../etc/passwd.xlsx", "solver/moz_rsa_solver_lines.py"):
        assert api.get("/inputs/inspect", params={"path": bad}).status_code == 400


def test_reading_an_output_workbook_as_an_input_is_a_clean_error(api):
    login(api, "valter")
    r = propose(api, input_path=str(REF_CO))
    assert r.status_code in (400, 409)


def test_audit_is_readable_and_chain_verifies(api):
    login(api, "valter")
    propose(api)
    rows = api.get("/audit", params={"last": 10}).json()
    assert any(r["event"] == "propose" and r["actor"] == "valter" for r in rows)
    assert api.get("/audit/verify").json()["ok"] is True
    assert api.get("/audit", params={"event": "propose"}).json()[0]["event"] == "propose"


def test_demo_users_are_created_only_on_request_with_planner_and_approver_roles(monkeypatch):
    import pytest
    from app.db import session_factory
    from app.services import auth as auth_svc
    from moz_planner import config
    with session_factory()() as db:
        made = auth_svc.seed_demo_users(db)
        assert set(made) <= {"demo_planner", "demo_approver"}
        assert auth_svc.seed_demo_users(db) == []                              # idempotent
    assert config.role_of("demo_planner") == "planner" and config.role_of("demo_approver") == "approver"
    monkeypatch.setenv("MOZ_COOKIE_SECURE", "1")
    with session_factory()() as db, pytest.raises(RuntimeError):
        auth_svc.seed_demo_users(db)                                           # never behind HTTPS
