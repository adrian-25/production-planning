from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from ..core.security import COOKIE, CurrentUser, current_user
from ..core.settings import get_settings
from ..db import get_db
from ..schemas import LoginIn
from ..services import auth

router = APIRouter(prefix="/auth", tags=["auth"])


def _me(u: CurrentUser) -> dict:
    return {"username": u.username, "display_name": u.display_name, "role": u.role,
            "permissions": [p for p in ("upload_input", "propose_changes", "apply_changes", "run_solver", "read_audit") if u.can(p)]}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    ip = request.client.host if request.client else ""
    try:
        token, user = auth.login(db, body.username, body.password, ip)
    except auth.TooManyAttempts:
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.") from None
    except auth.LoginError:
        raise HTTPException(status_code=401, detail="Invalid credentials") from None
    s = get_settings()
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=s.cookie_secure, max_age=s.session_ttl_hours * 3600, path="/")
    from moz_planner import config
    return _me(CurrentUser(user.username, user.display_name, config.role_of(user.username)))


@router.get("/me")
def me(user: CurrentUser = Depends(current_user)) -> dict:
    return _me(user)


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    auth.logout(db, request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}
