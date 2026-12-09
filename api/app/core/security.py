"""Passwords, session cookies, role checks and CSRF guard. Role names and permissions come from config/roles.json (single source)."""
import dataclasses
import datetime as dt
import hashlib
import hmac
import os
import secrets

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from moz_planner import config

from ..db import get_db
from ..models import AuthSession, User

COOKIE = "moz_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "moz-web"


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclasses.dataclass(frozen=True)
class CurrentUser:
    username: str
    display_name: str
    role: str

    def can(self, permission: str) -> bool:
        return config.can(self.username, permission)


def current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    token = request.cookies.get(COOKIE)
    unauthorized = HTTPException(status_code=401, detail="Not signed in")
    if not token:
        raise unauthorized
    now = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    row = db.execute(select(AuthSession, User).join(User, User.id == AuthSession.user_id)
                     .where(AuthSession.token_hash == token_hash(token))).first()
    if not row or row[0].revoked or row[0].expires < now:
        raise unauthorized
    user = row[1]
    return CurrentUser(user.username, user.display_name, config.role_of(user.username))


def require(permission: str):
    def dep(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if not user.can(permission):
            raise HTTPException(status_code=403, detail=f"Your role ({user.role}) may not do this ({permission})")
        return user
    return dep


def csrf_guard(request: Request) -> None:
    """Cookie auth + same-site cookie + a header a cross-site form cannot set."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(status_code=403, detail="Missing request header")
