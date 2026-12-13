# deps: fastapi, sqlalchemy
"""
FastAPI router exposing GET /health/ask-corpus returning corpus statistics.
Mirrors the structure of verdict_view_api.py.
"""
from __future__ import annotations

import sys as _sys
from os.path import abspath, dirname, join as _pj

_repo_root = abspath(_pj(dirname(dirname(dirname(__file__)))))
if _repo_root not in _sys.path:
    _sys.path.insert(0, _repo_root)

from datetime import datetime, timezone
from typing import Dict, Any

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

# Import the real data layer – never create a mock session here.
from app.db import get_session, Base
from app.models import AskCorpusDoc

router = APIRouter()


def _estimated_total_docs(db: "Session") -> int:
    """Row count for ``ask_corpus_index`` used by the health page.

    An exact ``count(*)`` scans the whole heap and runs multiple seconds on the
    live corpus (~644k rows, measured ~9.9s with a stale visibility map). On
    PostgreSQL we read the planner's ``reltuples`` estimate from ``pg_class``
    instead — a cheap catalog lookup (~0.2s) that is ~99% accurate, which is fine
    for a health/status figure (this is never a billed or correctness count).

    Falls back to the exact count whenever the estimate cannot be trusted, so
    behaviour off prod is unchanged:
      * non-PostgreSQL dialects (e.g. the SQLite test DB), and
      * the ``reltuples == -1`` sentinel PostgreSQL returns for a table that has
        never been VACUUM/ANALYZEd (a fresh CI DB) — serving ``-1`` would be wrong.
    """
    exact_stmt = select(func.count()).select_from(AskCorpusDoc)
    if db.get_bind().dialect.name != "postgresql":
        return db.execute(exact_stmt).scalar_one()
    est = db.execute(
        text("SELECT reltuples::bigint AS est FROM pg_class WHERE oid = :tbl::regclass"),
        {"tbl": AskCorpusDoc.__tablename__},
    ).scalar()
    if est is None or est < 0:
        return db.execute(exact_stmt).scalar_one()
    return int(est)


@router.get(
    "/health/ask-corpus",
    response_model=Dict[str, Any],
    status_code=status.HTTP_200_OK,
    summary="Corpus health statistics",
    tags=["health"],
)
async def get_ask_corpus_health(db: "Session" = Depends(get_session)) -> Dict[str, Any]:
    """Return statistics about the Ask‑Corpus index.

    * ``total_docs`` – total rows in ``ask_corpus_index``.
    * ``unique_servers`` – distinct ``server_id`` count.
    * ``last_indexed`` – ISO‑8601 timestamp of the newest ``indexed_at``.
    * ``index_age_seconds`` – seconds elapsed since ``last_indexed``.
    """
    # total rows (planner estimate on prod; exact count off prod — see helper)
    total_docs = _estimated_total_docs(db)

    # distinct servers
    uniq_stmt = select(func.count(func.distinct(AskCorpusDoc.server_id)))
    unique_servers = db.execute(uniq_stmt).scalar_one()

    # most recent indexed_at
    recent_stmt = (
        select(AskCorpusDoc.indexed_at)
        .order_by(AskCorpusDoc.indexed_at.desc())
        .limit(1)
    )
    last_indexed_row = db.execute(recent_stmt).scalar_one_or_none()

    if last_indexed_row is None:
        # No rows – return zeros and null timestamps.
        return {
            "total_docs": 0,
            "unique_servers": 0,
            "last_indexed": None,
            "index_age_seconds": None,
        }

    # Ensure datetime is timezone‑aware for subtraction.
    if last_indexed_row.tzinfo is None:
        last_indexed = last_indexed_row.replace(tzinfo=timezone.utc)
    else:
        last_indexed = last_indexed_row

    now = datetime.utcnow().replace(tzinfo=timezone.utc)
    age_seconds = int((now - last_indexed).total_seconds())

    return {
        "total_docs": total_docs,
        "unique_servers": unique_servers,
        "last_indexed": last_indexed.isoformat(),
        "index_age_seconds": age_seconds,
    }


# ---------------------------------------------------------------------------
# Self‑test – executed when the module is run directly.
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    from pathlib import Path

    # Add project root so 'app' package resolves.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from datetime import timedelta

    # Build a throwaway SQLite engine.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    # Create tables.
    Base.metadata.create_all(bind=engine)

    # Override the dependency.
    def _override_get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override_get_session

    # Seed a couple of rows using only required constructor kwargs.
    with SessionLocal() as db:
        now = datetime.utcnow().replace(tzinfo=timezone.utc)
        doc1 = AskCorpusDoc(server_id="srv-1", indexed_at=now)
        doc2 = AskCorpusDoc(server_id="srv-2", indexed_at=now - timedelta(hours=1))
        db.add_all([doc1, doc2])
        db.commit()

    client = TestClient(app)
    resp = client.get("/health/ask-corpus")
    if resp.status_code != 200:
        print(f"FAIL: unexpected status {resp.status_code}")
        sys.exit(1)
    data = resp.json()
    # Basic sanity checks.
    if not all(k in data for k in ("total_docs", "unique_servers", "last_indexed", "index_age_seconds")):
        print("FAIL: missing keys in response")
        sys.exit(1)
    if data["total_docs"] < 0 or data["unique_servers"] < 0 or data["index_age_seconds"] < 0:
        print("FAIL: negative values in response")
        sys.exit(1)

    # Non-PostgreSQL (SQLite here) must still serve the EXACT count — unchanged.
    if data["total_docs"] != 2:
        print(f"FAIL: sqlite fallback should be exact count 2, got {data['total_docs']}")
        sys.exit(1)

    # --- Two-pole on the PostgreSQL reltuples branch (stubbed; no live PG needed) ---
    class _Scalar:
        def __init__(self, v):
            self._v = v

        def scalar(self):
            return self._v

        def scalar_one(self):
            return self._v

    class _Dialect:
        name = "postgresql"

    class _Bind:
        dialect = _Dialect()

    class _StubPGSession:
        """Minimal Session surface _estimated_total_docs touches: a postgresql
        dialect, a reltuples catalog read, and the exact count(*) fallback."""

        def __init__(self, reltuples, exact_count):
            self._reltuples = reltuples
            self._exact_count = exact_count

        def get_bind(self):
            return _Bind()

        def execute(self, stmt, params=None):
            if "reltuples" in str(stmt).lower():
                return _Scalar(self._reltuples)
            return _Scalar(self._exact_count)  # the count(*) fallback path

    # Pole A (GREEN): a valid estimate is served as-is and is distinct from the
    # exact count, proving the fast path is actually taken (not silently counting).
    got = _estimated_total_docs(_StubPGSession(reltuples=637200, exact_count=644467))
    if got != 637200:
        print(f"FAIL: PG estimate path should return 637200, got {got}")
        sys.exit(1)

    # Pole B (anti-vanity Control-a): the reltuples == -1 sentinel (a table never
    # analysed) must NOT be served — it falls back to the exact count. Without the
    # guard the health page would publish -1.
    got = _estimated_total_docs(_StubPGSession(reltuples=-1, exact_count=644467))
    if got != 644467:
        print(f"FAIL: reltuples==-1 must fall back to exact count 644467, got {got}")
        sys.exit(1)

    # A NULL estimate (regclass absent from the catalog read) also falls back.
    got = _estimated_total_docs(_StubPGSession(reltuples=None, exact_count=644467))
    if got != 644467:
        print(f"FAIL: reltuples NULL must fall back to exact count, got {got}")
        sys.exit(1)

    print("PASS")
