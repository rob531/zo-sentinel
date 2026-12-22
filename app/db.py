"""SQLAlchemy engine + session dependency. The single data-access seam every
feature router depends on via `Depends(get_session)` -- the same contract the
factory modules already target. Postgres in deploy, sqlite in dev/CI.
"""
from __future__ import annotations
import os

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, declarative_base, Session

from .settings import settings


def _normalize_url(url: str) -> str:
    # Heroku/legacy DSNs come as postgres://; SQLAlchemy 2.x wants an explicit
    # driver. Normalise to psycopg (v3, already a CI/runtime dep).
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _normalize_url(settings.DATABASE_URL)
_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
Base = declarative_base()

# Ceiling for one statement issued by a web request. The app role's own limit is 2h, so a
# query whose client had long gone kept running: on 2026-12-21 three of them ran for 72 to
# 118 minutes and used all the database's CPU credit. Routes with a tighter budget still
# arm their own. Only request sessions carry it: migrations and background jobs use the
# engine or SessionLocal and set their own limits.
REQUEST_STATEMENT_TIMEOUT_MS = int(os.environ.get("REQUEST_STATEMENT_TIMEOUT_MS", "60000"))


class RequestSession(Session):
    pass


@event.listens_for(RequestSession, "after_begin")
def _bound_request_statements(session, transaction, connection):
    # after_begin, not once per session: SET LOCAL ends with each transaction
    if connection.dialect.name == "postgresql":
        connection.execute(text(f"SET LOCAL statement_timeout = {REQUEST_STATEMENT_TIMEOUT_MS}"))


RequestSessionLocal = sessionmaker(bind=engine, class_=RequestSession, autoflush=False,
                                   autocommit=False, future=True)


def get_session():
    """FastAPI dependency: one Session per request, always closed."""
    s: Session = RequestSessionLocal()
    try:
        yield s
    finally:
        s.close()


def init_db() -> None:
    """Create tables for dev/CI (Alembic owns schema in real deploys)."""
    from . import models  # noqa: F401  (register mappers)
    Base.metadata.create_all(bind=engine)
