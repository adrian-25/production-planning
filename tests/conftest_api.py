"""Shared fixtures for the API tests (imported by test_api_*.py)."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))

H = {"X-Requested-With": "moz-web"}


def dev_passwords() -> dict:
    from app.services.auth import ensure_dev_users_file
    ensure_dev_users_file()
    return {u["username"]: u["password"] for u in json.loads((ROOT / "config" / "dev_users.json").read_text(encoding="utf-8"))["users"]}


@pytest.fixture()
def api(sandbox, tmp_path, monkeypatch):
    """A fresh app, a fresh SQLite database, a sandboxed runs folder and the three dev users."""
    monkeypatch.setenv("MOZ_DB_URL", f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    monkeypatch.setenv("MOZ_SEED_DEV_USERS", "1")
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MOZ_APPROVAL_POLL_S", "0.05")
    from fastapi.testclient import TestClient

    from app.db import reset_engine
    from app.main import create_app
    from app.services import assistant, auth

    reset_engine()
    auth.reset_rate_limit()
    assistant.set_manager(None)
    with TestClient(create_app()) as c:
        yield c
    assistant.set_manager(None)
    reset_engine()


def login(client, user: str) -> None:
    r = client.post("/auth/login", json={"username": user, "password": dev_passwords()[user]}, headers=H)
    assert r.status_code == 200, r.text


@pytest.fixture()
def as_valter(api):
    login(api, "valter")
    return api


@pytest.fixture()
def db_factory(api):
    from app.db import session_factory
    return session_factory()
