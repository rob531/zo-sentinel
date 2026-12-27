"""Hourly indexing statistics for the ask-corpus index."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def _as_utc(value: datetime) -> datetime:
    """Treat naive database timestamps as UTC and normalize aware values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _hour_key(value: datetime) -> datetime:
    return _as_utc(value).replace(minute=0, second=0, microsecond=0)


def indexed_at_hourly(db: Session, hours: int) -> Dict[str, Any]:
    """Return document, server, and duplicate-hash counts by indexed hour."""
    if hours < 1:
        raise ValueError("hours must be at least 1")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(hours=hours)

    rows = db.execute(
        select(
            AskCorpusDoc.indexed_at,
            AskCorpusDoc.server_id,
            AskCorpusDoc.content_hash,
        ).where(
            AskCorpusDoc.indexed_at >= cutoff,
            AskCorpusDoc.indexed_at <= now,
        )
    ).all()

    docs_by_hour: Dict[datetime, List[tuple[str, str | None]]] = defaultdict(list)
    for indexed_at, server_id, content_hash in rows:
        if indexed_at is None:
            continue
        docs_by_hour[_hour_key(indexed_at)].append((server_id, content_hash))

    series: List[Dict[str, Any]] = []
    total_docs = 0
    for hour in sorted(docs_by_hour):
        bucket = docs_by_hour[hour]
        hashes = Counter(
            content_hash
            for _, content_hash in bucket
            if content_hash is not None
        )
        duplicate_hash_rows = sum(
            count for count in hashes.values() if count > 1
        )
        series.append(
            {
                "hour": hour.isoformat(),
                "doc_count": len(bucket),
                "server_count": len({server_id for server_id, _ in bucket}),
                "duplicate_hash_rows": duplicate_hash_rows,
            }
        )
        total_docs += len(bucket)

    return {
        "hours": hours,
        "series": series,
        "total_docs": total_docs,
    }


# Keep common service-layer names available to thin routers.
get_indexed_at_hourly = indexed_at_hourly
indexed_at_series = indexed_at_hourly
compute_indexed_at_hourly = indexed_at_hourly


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    seeded_now = datetime.now(timezone.utc).replace(tzinfo=None)
    current_hour = seeded_now.replace(minute=0, second=0, microsecond=0)
    previous_hour = current_hour - timedelta(hours=1)

    with TestSession() as seeded_session:
        seeded_session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-current-1",
                    snippet="current one",
                    terms={},
                    content_hash="repeated-hash",
                    indexed_at=current_hour,
                ),
                AskCorpusDoc(
                    server_id="server-current-2",
                    snippet="current two",
                    terms={},
                    content_hash="repeated-hash",
                    indexed_at=current_hour,
                ),
                AskCorpusDoc(
                    server_id="server-previous-1",
                    snippet="previous one",
                    terms={},
                    content_hash="previous-hash",
                    indexed_at=previous_hour,
                ),
                AskCorpusDoc(
                    server_id="server-previous-2",
                    snippet="previous two",
                    terms={},
                    content_hash="previous-hash-2",
                    indexed_at=previous_hour,
                ),
            ]
        )
        seeded_session.commit()

    def override_get_session() -> Iterable[Session]:
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/ask-corpus/indexed-at")
    def indexed_at_route(
        hours: int = 24,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return indexed_at_hourly(db, hours)

    response = TestClient(test_app).get(
        "/api/ask-corpus/indexed-at", params={"hours": 2}
    )
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["series"]) == 2
    assert sum(item["doc_count"] for item in payload["series"]) == 4
    assert any(item["duplicate_hash_rows"] >= 1 for item in payload["series"])
    print("PASS")