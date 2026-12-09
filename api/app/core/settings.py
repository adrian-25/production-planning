"""Settings from the environment only (no secrets or hosts in code)."""
import dataclasses
import functools
import os

from .. import ROOT


@dataclasses.dataclass(frozen=True)
class Settings:
    db_url: str
    session_ttl_hours: int
    cookie_secure: bool
    cors_origins: tuple[str, ...]
    inline_worker: bool
    assistant_model: str
    assistant_use_login: bool
    max_upload_mb: int
    approval_poll_s: float
    app_env: str


@functools.lru_cache
def get_settings() -> Settings:
    e = os.environ
    return Settings(
        db_url=e.get("MOZ_DB_URL", f"sqlite:///{(ROOT / 'runs' / 'app.db').as_posix()}"),
        session_ttl_hours=int(e.get("MOZ_SESSION_TTL_HOURS", "12")),
        cookie_secure=e.get("MOZ_COOKIE_SECURE", "0") == "1",
        cors_origins=tuple(x for x in e.get("MOZ_CORS_ORIGINS", "").split(",") if x),
        inline_worker=e.get("MOZ_INLINE_WORKER", "0") == "1",
        assistant_model=e.get("MOZ_ASSISTANT_MODEL", "sonnet"),
        assistant_use_login=e.get("MOZ_ASSISTANT_USE_LOGIN", "0") == "1",      # dev only: use the developer's own `claude /login`
        max_upload_mb=int(e.get("MOZ_MAX_UPLOAD_MB", "50")),
        approval_poll_s=float(e.get("MOZ_APPROVAL_POLL_S", "1.0")),
        app_env=e.get("APP_ENV", ""),                                  # "local" only on a laptop; empty or anything else refuses the seeded and demo logins
    )
