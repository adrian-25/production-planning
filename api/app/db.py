"""Database engine and session. SQLite locally, Postgres on Azure: the same models."""
import functools
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .core.settings import get_settings


class Base(DeclarativeBase):
    pass


@functools.lru_cache
def get_engine() -> Engine:
    url = get_settings().db_url
    kw = {"connect_args": {"check_same_thread": False, "timeout": 30}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    return create_engine(url, **kw)


@functools.lru_cache
def session_factory() -> sessionmaker:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = session_factory()()
    try:
        yield db
    finally:
        db.close()


def reset_engine() -> None:
    """For tests: drop cached engine/session factory so a new MOZ_DB_URL takes effect."""
    get_engine.cache_clear()
    session_factory.cache_clear()
    get_settings.cache_clear()
