"""logic.py -- service data and computation layer for indexed-at age buckets."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


_BUCKETS = ("0-1d", "1-7d", "7-30d", "30-90d", "90d+")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _bucket_for_age(age_days: float) -> str:
    if age_days < 1:
        return "0-1d"
    if age_days < 7:
        return "1-7d"
    if age_days < 30:
        return "7-30d"
    if age_days < 90:
        return "30-90d"
    return "90d+"


def indexed_at_age_buckets(
    db: Session,
    days: int = 30,
    now: datetime | None = None,
) -> Dict[str, Any]:
    """Build the recency-bucket report from the real corpus index."""
    generated_at = _as_utc(now or datetime.now(timezone.utc))
    rows = db.execute(
        select(
            AskCorpusDoc.server_id,
            AskCorpusDoc.content_hash,
            AskCorpusDoc.indexed_at,
        )
    ).all()

    bucket_docs: Dict[str, int] = {bucket: 0 for bucket in _BUCKETS}
    bucket_servers: Dict[str, set[str]] = {bucket: set() for bucket in _BUCKETS}
    hash_servers: Dict[str, set[str]] = {}
    hash_doc_counts: Dict[str, int] = {}

    for server_id, content_hash, indexed_at in rows:
        if indexed_at is None:
            continue
        age_days = max(
            0.0,
            (generated_at - _as_utc(indexed_at)).total_seconds() / 86400.0,
        )
        bucket = _bucket_for_age(age_days)
        bucket_docs[bucket] += 1
        bucket_servers[bucket].add(str(server_id))

        if content_hash:
            hash_servers.setdefault(content_hash, set()).add(str(server_id))
            hash_doc_counts[content_hash] = hash_doc_counts.get(content_hash, 0) + 1

    buckets = [
        {
            "bucket": bucket,
            "docs": bucket_docs[bucket],
            "servers": len(bucket_servers[bucket]),
        }
        for bucket in _BUCKETS
    ]
    duplicate_content_hashes = [
        {
            "content_hash": content_hash,
            "doc_count": hash_doc_counts[content_hash],
        }
        for content_hash in sorted(hash_servers)
        if len(hash_servers[content_hash]) > 1
    ]

    return {
        "days": days,
        "generated_at": generated_at.isoformat(),
        "buckets": buckets,
        "duplicate_content_hashes": duplicate_content_hashes,
    }


def build_age_buckets(
    db: Session,
    days: int = 30,
    now: datetime | None = None,
) -> Dict[str, Any]:
    """Compatibility name for the age-bucket report."""
    return indexed_at_age_buckets(db, days=days, now=now)


def get_age_buckets(
    db: Session,
    days: int = 30,
    now: datetime | None = None,
) -> Dict[str, Any]:
    """Compatibility name for the age-bucket report."""
    return indexed_at_age_buckets(db, days=days, now=now)


def duplicate_content_hashes(db: Session) -> List[Dict[str, Any]]:
    """Return hashes present on more than one distinct server."""
    report = indexed_at_age_buckets(db)
    return report["duplicate_content_hashes"]


def __main__() -> None:
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    Session = sessionmaker(bind=engine)

    def override_session():
        with Session() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/ask-corpus/indexed-at-age-buckets")
    def endpoint(days: int = 30, db: Session = Depends(get_session)):
        return indexed_at_age_buckets(db, days=days)

    test_app.dependency_overrides[get_session] = override_session

    now = datetime.now(timezone.utc)
    with Session() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-a",
                    content_hash="hash-duplicate",
                    indexed_at=now - timedelta(hours=12),
                    snippet="first",
                    terms="alpha",
                ),
                AskCorpusDoc(
                    server_id="server-b",
                    content_hash="hash-duplicate",
                    indexed_at=now - timedelta(days=3),
                    snippet="second",
                    terms="beta",
                ),
                AskCorpusDoc(
                    server_id="server-c",
                    content_hash="hash-b",
                    indexed_at=now - timedelta(days=10),
                    snippet="third",
                    terms="gamma",
                ),
                AskCorpusDoc(
                    server_id="server-d",
                    content_hash="hash-c",
                    indexed_at=now - timedelta(days=100),
                    snippet="fourth",
                    terms="delta",
                ),
            ]
        )
        session.commit()

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get(
        "/api/ask-corpus/indexed-at-age-buckets",
        params={"days": 365},
    )
    assert response.status_code == 200
    payload = response.json()
    assert sum(bucket["docs"] for bucket in payload["buckets"]) == 4
    assert {
        item["content_hash"] for item in payload["duplicate_content_hashes"]
    } == {"hash-duplicate"}
    assert any(
        item["content_hash"] == "hash-duplicate"
        and item["doc_count"] == 2
        for item in payload["duplicate_content_hashes"]
    )
    print("PASS")


if __name__ == "__main__":
    __main__()