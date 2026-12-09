import collections
import datetime as dt
import json
import os
import secrets
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from moz_planner import config

from ..core.security import hash_password, new_token, token_hash, verify_password
from ..core.settings import get_settings
from ..models import AuthSession, User

_FAILS: dict[str, collections.deque] = collections.defaultdict(collections.deque)
MAX_FAILS, WINDOW_S = 5, 900
_DUMMY = hash_password("not-a-real-password")      # verify against something when the user does not exist (same timing)


class LoginError(Exception):
    pass


class TooManyAttempts(Exception):
    pass


def _key(username: str, ip: str) -> str:
    return f"{username.strip().lower()}|{ip}"


def reset_rate_limit() -> None:
    _FAILS.clear()


def login(db: Session, username: str, password: str, ip: str = "") -> tuple[str, User]:
    k = _key(username, ip)
    q = _FAILS[k]
    now = time.monotonic()
    while q and now - q[0] > WINDOW_S:
        q.popleft()
    if len(q) >= MAX_FAILS:
        raise TooManyAttempts()
    user = db.execute(select(User).where(User.username == username.strip().lower())).scalar_one_or_none()
    ok = verify_password(password, user.password_hash if user else _DUMMY)
    if not user or not ok:
        q.append(now)
        raise LoginError()
    q.clear()
    token = new_token()
    ttl = dt.timedelta(hours=get_settings().session_ttl_hours)
    db.add(AuthSession(token_hash=token_hash(token), user_id=user.id,
                       expires=dt.datetime.now(dt.UTC).replace(tzinfo=None) + ttl))
    db.commit()
    return token, user


def logout(db: Session, token: str | None) -> None:
    if not token:
        return
    row = db.execute(select(AuthSession).where(AuthSession.token_hash == token_hash(token))).scalar_one_or_none()
    if row:
        row.revoked = True
        db.commit()


DEV_USERS = (("punyadeep", "Punyadeep (approver)"), ("valter", "Valter Dos Santos Rodrigues (planner)"), ("guest", "Guest (viewer)"))


def ensure_dev_users_file(path=None):
    """Create config/dev_users.json with random dev passwords when it does not exist (the file is git-ignored; local prototype only)."""
    path = path or config.ROOT / "config" / "dev_users.json"
    if not path.exists():
        doc = {"_doc": "LOCAL PROTOTYPE LOGINS ONLY (git-ignored). Roles come from config/roles.json; guest is not listed there, so it is a viewer. Real sign-in is company SSO later.",
               "users": [{"username": u, "display_name": d, "password": secrets.token_urlsafe(9)} for u, d in DEV_USERS]}
        path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return path


DEMO_PASSWORD = "moz-demo-2026"  # noqa: S105          # a fixed, public, local-demo-only password; the demo users exist only when MOZ_DEMO_LOGIN=1 (see seed_demo_users)
DEMO_USERS = (("demo_planner", "Demo planner (role: planner)"), ("demo_approver", "Demo approver (role: approver)"))


def seed_demo_users(db: Session) -> list[str]:
    """Two fixed demo logins for showing the two-person approval flow. Local only: refused when cookies are Secure (HTTPS deployments). Roles are in config/roles.json."""
    if os.environ.get("MOZ_COOKIE_SECURE") == "1":
        raise RuntimeError("MOZ_DEMO_LOGIN is for local demos only; refusing to create fixed-password users behind HTTPS")
    made = []
    for name, display in DEMO_USERS:
        if not db.execute(select(User).where(User.username == name)).scalar_one_or_none():
            db.add(User(username=name, display_name=display, password_hash=hash_password(DEMO_PASSWORD)))
            made.append(name)
    db.commit()
    return made


def seed_users(db: Session, path=None) -> list[str]:
    """Create missing dev users from config/dev_users.json. Never overwrites an existing password."""
    path = ensure_dev_users_file(path)
    made = []
    for u in json.loads(path.read_text(encoding="utf-8"))["users"]:
        name = u["username"].strip().lower()
        if not db.execute(select(User).where(User.username == name)).scalar_one_or_none():
            db.add(User(username=name, display_name=u["display_name"], password_hash=hash_password(u["password"])))
            made.append(name)
    db.commit()
    return made
