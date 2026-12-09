"""API against the GCPL backend standard: health, headers, request id, generic 500, seed gating, scrubbing, pagination, migrations,
the web client's endpoints against the OpenAPI description, and the import boundary of the domain package."""
import ast
import pathlib
import re
import sqlite3

import pytest

from conftest_api import H, api, db_factory, login  # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parent.parent


# ---------- health ----------
def test_health_503_when_the_database_is_unreachable(api, monkeypatch):
    import app.main as m

    def boom():
        raise OSError("db down at C:\\secret\\place")
    monkeypatch.setattr(m, "session_factory", boom)
    r = api.get("/health")
    assert r.status_code == 503 and r.json()["status"] == "degraded" and r.json()["database"] == "unreachable"
    assert "secret" not in r.text                                   # the cause goes to the log, not to the client


def test_app_version_equals_pyproject():
    import app.main as m
    assert re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1) == m.APP_VERSION


# ---------- headers and request id ----------
def test_security_headers_and_request_id(api):
    r = api.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert re.fullmatch(r"[0-9a-f]{16}", r.headers["x-request-id"])


def test_a_good_incoming_request_id_is_kept_and_a_bad_one_replaced(api):
    assert api.get("/health", headers={"X-Request-ID": "abc-12345678"}).headers["x-request-id"] == "abc-12345678"
    bad = api.get("/health", headers={"X-Request-ID": "x y\"<script>"}).headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{16}", bad)


def test_access_log_has_path_status_and_request_id_but_not_the_query(api, caplog):
    import logging
    login(api, "guest")
    with caplog.at_level(logging.INFO, logger="moz.api"):
        api.get("/inputs/inspect", params={"path": "fixtures/inputs/SECRETISH.xlsx"})
    line = " ".join(r.getMessage() for r in caplog.records)
    assert "/inputs/inspect" in line and "request " in line and "SECRETISH" not in line


# ---------- generic 500 ----------
def test_an_unexpected_error_is_a_generic_500_with_a_request_id_and_no_details(api):
    from fastapi.testclient import TestClient

    from app.main import create_app
    app = create_app()

    @app.get("/boom")
    def boom():
        raise RuntimeError(f"secret detail in {ROOT}")
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/boom")
    assert r.status_code == 500 and "request_id" in r.json() and r.headers["x-request-id"] == r.json()["request_id"]
    assert "secret detail" not in r.text and str(ROOT) not in r.text and "Traceback" not in r.text


def test_refusals_keep_their_message_but_not_server_paths(api):
    login(api, "valter")
    r = api.post("/runs/sheet", json={"run": "nope/constrained", "sheet": "Dashboard"}, headers=H)
    assert r.status_code == 400 and str(ROOT) not in r.text


# ---------- seeded logins only on a laptop ----------
@pytest.mark.parametrize("flag", ["MOZ_SEED_DEV_USERS", "MOZ_DEMO_LOGIN"])
def test_seeded_and_demo_users_refuse_to_start_outside_local(sandbox, tmp_path, monkeypatch, flag):
    monkeypatch.setenv("MOZ_DB_URL", f"sqlite:///{(tmp_path / 's.db').as_posix()}")
    monkeypatch.setenv(flag, "1")
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("MOZ_COOKIE_SECURE", raising=False)
    from fastapi.testclient import TestClient

    from app.db import reset_engine
    from app.main import create_app
    reset_engine()
    with pytest.raises(RuntimeError, match="APP_ENV=local"), TestClient(create_app()):
        pass
    monkeypatch.setenv("APP_ENV", "production")
    reset_engine()
    with pytest.raises(RuntimeError, match="APP_ENV=local"), TestClient(create_app()):
        pass
    reset_engine()


# ---------- scrubbing ----------
def test_scrub_removes_server_paths_secrets_and_caps_length():
    from app.core.scrub import scrub
    from moz_planner import config
    s = scrub(f"failed reading {config.ROOT}\\runs\\x.xlsx with sk-abcdefghijklmnopqrstuvwxyz123456 for C:\\Users\\Someone\\file.txt")
    assert "<project>" in s and str(config.ROOT) not in s and "sk-abc" not in s and "Someone" not in s
    assert len(scrub("x" * 5000)) <= 610


def test_a_failed_job_stores_a_scrubbed_error(api, db_factory):
    from app.services import jobs
    from moz_planner import config

    def runner(*a, **k):
        raise RuntimeError(f"cannot open {config.ROOT}\\runs\\private.xlsx")
    with db_factory() as db:
        jobs.enqueue(db, {"input_path": "x", "name": "n", "mode": "both", "preview": True}, requested_by="valter", approved_by="punyadeep")
        job = jobs.run_next(db, runner)
        assert job.status == "failed" and str(config.ROOT) not in job.error and "<project>" in job.error


# ---------- pagination ----------
def test_lists_are_paged_and_bounded(api):
    login(api, "guest")
    all_runs = api.get("/runs").json()
    assert len(all_runs) >= 2
    assert api.get("/runs", params={"limit": 1}).json() == all_runs[:1]
    assert api.get("/runs", params={"limit": 1, "offset": 1}).json() == all_runs[1:2]
    assert api.get("/runs", params={"limit": 0}).status_code == 422
    assert api.get("/changes", params={"limit": 501}).status_code == 422
    assert api.get("/changes", params={"offset": -1}).status_code == 422


# ---------- migrations (one test per migration) ----------
def _migrate_to(tmp_path, monkeypatch, rev):
    from alembic import command
    from alembic.config import Config

    from app.db import reset_engine
    db = tmp_path / "m.db"
    monkeypatch.setenv("MOZ_DB_URL", f"sqlite:///{db.as_posix()}")
    reset_engine()
    cfg = Config(str(ROOT / "api" / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "api" / "alembic"))
    command.upgrade(cfg, rev)
    return cfg, db


def _columns(db, table):
    with sqlite3.connect(db) as c:
        return {r[1] for r in c.execute(f"pragma table_info({table})")}


def test_migration_0001_creates_the_schema(tmp_path, monkeypatch):
    _, db = _migrate_to(tmp_path, monkeypatch, "0001")
    with sqlite3.connect(db) as c:
        tables = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
    assert {"users", "auth_sessions", "jobs", "approval_requests"} <= tables
    assert "progress" not in _columns(db, "jobs")


def test_migration_0002_adds_job_progress_and_can_be_reversed(tmp_path, monkeypatch):
    from alembic import command
    cfg, db = _migrate_to(tmp_path, monkeypatch, "0002")
    assert "progress" in _columns(db, "jobs")
    command.downgrade(cfg, "0001")
    assert "progress" not in _columns(db, "jobs")
    command.upgrade(cfg, "head")
    assert "progress" in _columns(db, "jobs")


# ---------- the web client's endpoints exist in the API ----------
def _client_calls():
    src = (ROOT / "web" / "src" / "api" / "endpoints.ts").read_text(encoding="utf-8")
    calls = set()
    for m in re.finditer(r"request\(\s*'(GET|POST|DELETE|PUT)',\s*[`']([^`']+)[`']", src):
        calls.add((m.group(1), m.group(2)))
    for m in re.finditer(r"(?:apiUrl|streamPost)\(\s*[`']([^`']+)[`']", src):
        calls.add(("POST" if "messages" in m.group(1) else "GET", m.group(1)))
    return {(meth, re.sub(r"\$\{[^}]+\}", "{x}", path).split("?")[0]) for meth, path in calls}


def test_every_endpoint_the_web_client_calls_is_in_the_openapi_description(api):
    spec = api.app.openapi()["paths"]
    norm = {re.sub(r"\{[^}]+\}", "{x}", p): set(v) for p, v in spec.items()}
    calls = _client_calls()
    assert len(calls) >= 25, "the extractor should find the client's calls"
    missing = [(m, p) for m, p in calls if m.lower() not in norm.get(p, set())]
    assert not missing, missing


# ---------- import boundary: the domain package knows nothing of the web ----------
def test_moz_planner_does_not_import_the_web_layers():
    banned = {"fastapi", "starlette", "sqlalchemy", "alembic", "app", "uvicorn", "sse_starlette"}
    bad = []
    for f in (ROOT / "moz_planner").rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else []
            bad += [(str(f.relative_to(ROOT)), n) for n in names if n.split(".")[0] in banned]
    assert not bad, bad
