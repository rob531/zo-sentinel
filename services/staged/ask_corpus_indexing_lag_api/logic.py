"""Data and computation layer for the ask-corpus indexing-lag API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


FRESH_MAX_SECONDS = 86400
STALE_MAX_SECONDS = 604800


def _coerce_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def compute_indexing_lag(rows: list[dict], now: datetime) -> list[dict]:
    """Compute per-document indexing age and staleness bands."""
    current = _coerce_datetime(now)
    if current is None:
        raise ValueError("now must be a datetime or ISO8601 string")

    results: list[dict] = []
    for row in rows:
        indexed_at = _coerce_datetime(row.get("indexed_at"))
        if indexed_at is None:
            continue

        age_seconds = int((current - indexed_at).total_seconds())
        if age_seconds < FRESH_MAX_SECONDS:
            lag_band = "fresh"
        elif age_seconds < STALE_MAX_SECONDS:
            lag_band = "stale"
        else:
            lag_band = "very_stale"

        results.append(
            {
                "server_id": row.get("server_id"),
                "indexed_at": indexed_at.isoformat(),
                "age_seconds": age_seconds,
                "lag_band": lag_band,
            }
        )
    return results


def fetch_indexing_lag_rows(db: Session) -> list[dict]:
    """Read the indexed corpus documents from the real app database."""
    records = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.indexed_at)
    ).all()
    return [
        {"server_id": server_id, "indexed_at": indexed_at}
        for server_id, indexed_at in records
    ]


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine)

    local_app = FastAPI()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/ask-corpus/indexing-lag")
    def indexing_lag(db: Session = Depends(get_session)):
        rows = fetch_indexing_lag_rows(db)
        servers = compute_indexing_lag(rows, datetime.now(timezone.utc))
        lag_bands = {"fresh": 0, "stale": 0, "very_stale": 0}
        for server in servers:
            lag_bands[server["lag_band"]] += 1
        return {
            "count": len(servers),
            "lag_bands": lag_bands,
            "servers": servers,
            "as_of": datetime.now(timezone.utc).isoformat(),
        }

    now = datetime.now(timezone.utc)
    with TestingSession() as db:
        db.add_all(
            [
                AskCorpusDoc(
                    server_id="fresh-server",
                    indexed_at=now - __import__("datetime").timedelta(seconds=100),
                    snippet="fresh",
                    terms="fresh",
                    content_hash="fresh-hash",
                ),
                AskCorpusDoc(
                    server_id="stale-server",
                    indexed_at=now - __import__("datetime").timedelta(seconds=86400),
                    snippet="stale",
                    terms="stale",
                    content_hash="stale-hash",
                ),
                AskCorpusDoc(
                    server_id="very-stale-server",
                    indexed_at=now - __import__("datetime").timedelta(seconds=604800),
                    snippet="very stale",
                    terms="very stale",
                    content_hash="very-stale-hash",
                ),
            ]
        )
        db.commit()

    client = TestClient(local_app)
    response = client.get("/api/ask-corpus/indexing-lag")
    assert response.status_code == 200
    payload = response.json()
    assert payload["lag_bands"] == {"fresh": 1, "stale": 1, "very_stale": 1}
    assert payload["count"] == 3
    assert all(
        server["lag_band"] in {"fresh", "stale", "very_stale"}
        for server in payload["servers"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()