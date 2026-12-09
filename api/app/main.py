"""FastAPI application factory."""
import contextlib
import logging
import os
import pathlib

from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from sqlalchemy import text

from moz_planner import config

from . import worker_loop
from .core import errors
from .core.middleware import RequestContextMiddleware
from .core.security import csrf_guard
from .core.settings import get_settings
from .db import session_factory
from .routers import assistant, auth, planning
from .services import assistant as assistant_svc
from .services import auth as auth_svc

API_DIR = pathlib.Path(__file__).resolve().parents[1]
APP_VERSION = "0.1.0"                    # keep equal to pyproject.toml (a test checks)


def migrate() -> None:
    """One migration command: alembic upgrade head."""
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "alembic"))
    command.upgrade(cfg, "head")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    migrate()
    if os.environ.get("MOZ_SEED_DEV_USERS") == "1" or os.environ.get("MOZ_DEMO_LOGIN") == "1":
        if get_settings().app_env != "local":
            raise RuntimeError("MOZ_SEED_DEV_USERS and MOZ_DEMO_LOGIN create local test users and only run with APP_ENV=local; refusing to start")
    if os.environ.get("MOZ_SEED_DEV_USERS") == "1":
        with session_factory()() as db:
            auth_svc.seed_users(db)
    if os.environ.get("MOZ_DEMO_LOGIN") == "1":
        with session_factory()() as db:
            auth_svc.seed_demo_users(db)
    stop = None
    if get_settings().inline_worker:
        _, stop = worker_loop.start_thread()
    yield
    if stop:
        stop.set()
    await assistant_svc.get_manager().close_all()


def create_app() -> FastAPI:
    app = FastAPI(title="MOZ/RSA Planning Assistant API", version=APP_VERSION, lifespan=lifespan,
                  docs_url="/docs" if os.environ.get("MOZ_ENABLE_DOCS") == "1" else None, redoc_url=None, openapi_url="/openapi.json" if os.environ.get("MOZ_ENABLE_DOCS") == "1" else None)
    s = get_settings()
    if s.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(s.cors_origins), allow_credentials=True,
                           allow_methods=["GET", "POST", "DELETE"], allow_headers=["content-type", "x-requested-with"])

    app.add_middleware(RequestContextMiddleware)
    errors.install(app)

    @app.get("/health")
    def health() -> JSONResponse:
        """No login. 503 when the database cannot be reached, so a deploy check or a load balancer sees it."""
        ok, _ = config.solver_pinned_ok()
        try:
            with session_factory()() as db:
                db.execute(text("select 1"))
            database = "ok"
        except Exception:
            logging.getLogger("moz.api").exception("health check: database not reachable")
            database = "unreachable"
        body = {"status": "ok" if database == "ok" else "degraded", "version": APP_VERSION, "database": database, "solver_pinned": ok}
        return JSONResponse(body, status_code=200 if database == "ok" else 503)

    for r in (auth.router, planning.router, assistant.router):
        app.include_router(r, dependencies=[Depends(csrf_guard)])
    return app


app = create_app()
