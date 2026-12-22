import json
import time
from collections import Counter

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.db import get_session
from app.models import AskCorpusDoc

router = APIRouter(prefix="/api/ask/corpus", tags=["corpus"])


class CorpusHealthResponse(BaseModel):
    size: int
    last_indexed_at: str | None
    term_distribution: dict[str, int]
    hash_distribution: dict[str, int]


# The table holds one row per scored server (hundreds of thousands, each with a term index).
# This page used to load every row into the web worker, which then ran out of memory. The
# database counts instead, terms come from a small sample, and the answer is kept for an hour.
TERM_SAMPLE_DOCS = 500
TOP_TERMS = 100
TOP_HASH_PREFIXES = 100
_CACHE_SECONDS = 3600.0
_CACHE: dict = {"at": 0.0, "value": None}


def _terms_of(raw) -> list[str]:
    """Terms of one document: {field: [terms]}, a list, or either of those as text."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = raw.split(",") if "," in raw else raw.split()
    if isinstance(raw, dict):
        raw = [t for v in raw.values() for t in (v if isinstance(v, list) else [v])]
    return [s for s in (str(t).strip() for t in raw or []) if s]


def health(session: Session) -> CorpusHealthResponse:
    size, last = session.execute(
        select(func.count(), func.max(AskCorpusDoc.indexed_at)).select_from(AskCorpusDoc)).one()

    term_counts: Counter = Counter()
    for raw in session.execute(select(AskCorpusDoc.terms).limit(TERM_SAMPLE_DOCS)).scalars():
        term_counts.update(_terms_of(raw))

    prefix = func.substr(AskCorpusDoc.content_hash, 1, 8)
    n = func.count()
    hashes = session.execute(
        select(prefix, n).where(AskCorpusDoc.content_hash.is_not(None))
        .group_by(prefix).order_by(n.desc(), prefix).limit(TOP_HASH_PREFIXES)).all()

    return CorpusHealthResponse(
        size=size,
        last_indexed_at=last.isoformat() if last else None,
        term_distribution=dict(term_counts.most_common(TOP_TERMS)),
        hash_distribution={h: int(c) for h, c in hashes if h},
    )


@router.get("/health", response_model=CorpusHealthResponse)
def get_health(session: Session = Depends(get_session)) -> CorpusHealthResponse:
    now = time.monotonic()
    if _CACHE["value"] is None or now - _CACHE["at"] > _CACHE_SECONDS:
        _CACHE.update(value=health(session), at=now)
    return _CACHE["value"]


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient
    from datetime import datetime, timezone

    that_app = FastAPI()
    that_app.include_router(router)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    from app.models import Base

    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    t_session = TestingSession()

    t_session.add(AskCorpusDoc(
        content_hash="abc123def456",
        indexed_at=datetime(2024, 1, 15, 10, 30, 0, tzinfo=timezone.utc),
        server_id="srv-001",
        snippet="Python async patterns",
        terms='["python", "async", "fastapi"]',
    ))
    t_session.add(AskCorpusDoc(
        content_hash="xyz789abc123",
        indexed_at=datetime(2024, 1, 20, 14, 0, 0, tzinfo=timezone.utc),
        server_id="srv-002",
        snippet="SQLAlchemy ORM usage",
        terms='["sqlalchemy", "orm", "database"]',
    ))
    t_session.add(AskCorpusDoc(
        content_hash="abc123def456",
        indexed_at=datetime(2024, 1, 25, 9, 15, 0, tzinfo=timezone.utc),
        server_id="srv-003",
        snippet="More Python patterns",
        terms='["python", "patterns", "api"]',
    ))
    t_session.commit()

    that_app.dependency_overrides[get_session] = lambda: t_session

    client = TestClient(that_app)
    resp = client.get("/api/ask/corpus/health")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"

    data = resp.json()
    assert "size" in data, "Missing 'size' field"
    assert "last_indexed_at" in data, "Missing 'last_indexed_at' field"
    assert "term_distribution" in data, "Missing 'term_distribution' field"
    assert "hash_distribution" in data, "Missing 'hash_distribution' field"

    assert data["size"] == 3, f"Expected size=3, got {data['size']}"
    assert data["last_indexed_at"] is not None, "Expected last_indexed_at to be set"
    assert "python" in data["term_distribution"], "Expected 'python' in term_distribution"
    assert data["term_distribution"]["python"] == 2, f"Expected python count=2, got {data['term_distribution']['python']}"
    assert "abc123de" in data["hash_distribution"], "Expected 'abc123de' in hash_distribution"
    assert data["hash_distribution"]["abc123de"] == 2, f"Expected hash count=2, got {data['hash_distribution']['abc123de']}"

    print("PASS")