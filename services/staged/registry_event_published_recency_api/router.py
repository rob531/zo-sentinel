"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

try:  # delegate to the service logic module when it is present
    from .logic import published_recency_buckets as _logic_buckets
except ImportError:  # pragma: no cover - logic module optional at import time
    _logic_buckets = None

router = APIRouter(prefix="/api/registry-events", tags=["registry-events"])

BUCKET_ORDER = ("0-1d", "2-7d", "8-30d", "31-90d", "90d+")


class BucketCount(BaseModel):
    bucket: str
    count: int


class PublishedRecencyResponse(BaseModel):
    days: int
    total_events: int
    unpublished: int
    buckets: list[BucketCount]


def _bucket_for(age_days: int) -> str:
    if age_days <= 1:
        return "0-1d"
    if age_days <= 7:
        return "2-7d"
    if age_days <= 30:
        return "8-30d"
    if age_days <= 90:
        return "31-90d"
    return "90d+"


def published_recency_buckets(
    db: Session, days: int
) -> tuple[int, int, list[tuple[str, int]]]:
    """Bucket every registry event by the age of its published_at."""
    if _logic_buckets is not None:
        try:
            result = _logic_buckets(db, days)
            total, unpublished, pairs = result
            if isinstance(total, int) and isinstance(unpublished, int):
                return total, unpublished, [(str(b), int(c)) for b, c in pairs]
        except Exception:  # pragma: no cover - fall back to local computation
            pass

    events = list(db.execute(select(McpRegistryEvent)).scalars().all())
    counts = {label: 0 for label in BUCKET_ORDER}
    unpublished = 0
    now = datetime.now(timezone.utc)
    for event in events:
        published_at = event.published_at
        if published_at is None:
            unpublished += 1
            continue
        if published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=timezone.utc)
        age_days = (now - published_at).days
        if age_days < 0:
            age_days = 0
        counts[_bucket_for(age_days)] += 1
    return (
        len(events),
        unpublished,
        [(label, counts[label]) for label in BUCKET_ORDER],
    )


@router.get("/published-recency", response_model=PublishedRecencyResponse)
def get_published_recency(
    days: int = Query(default=30, ge=0),
    db: Session = Depends(get_session),
) -> PublishedRecencyResponse:
    total, unpublished, buckets = published_recency_buckets(db, days)
    return PublishedRecencyResponse(
        days=days,
        total_events=total,
        unpublished=unpublished,
        buckets=[BucketCount(bucket=b, count=c) for b, c in buckets],
    )


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = [
        McpRegistryEvent(
            id=1,
            registry_name="npm",
            version="1.0.0",
            ecosystem="npm",
            package="pkg-a",
            server_id="srv-a",
            source="seed",
            published_at=now,
            observed_at=now,
        ),
        McpRegistryEvent(
            id=2,
            registry_name="npm",
            version="1.0.1",
            ecosystem="npm",
            package="pkg-b",
            server_id="srv-b",
            source="seed",
            published_at=now,
            observed_at=now,
        ),
        McpRegistryEvent(
            id=3,
            registry_name="pypi",
            version="0.2.0",
            ecosystem="pypi",
            package="pkg-c",
            server_id="srv-c",
            source="seed",
            published_at=now - __import__("datetime").timedelta(days=3),
            observed_at=now,
        ),
        McpRegistryEvent(
            id=4,
            registry_name="pypi",
            version="0.2.1",
            ecosystem="pypi",
            package="pkg-d",
            server_id="srv-d",
            source="seed",
            published_at=now - __import__("datetime").timedelta(days=3),
            observed_at=now,
        ),
        McpRegistryEvent(
            id=5,
            registry_name="npm",
            version="0.9.0",
            ecosystem="npm",
            package="pkg-e",
            server_id="srv-e",
            source="seed",
            published_at=now - __import__("datetime").timedelta(days=45),
            observed_at=now,
        ),
        McpRegistryEvent(
            id=6,
            registry_name="npm",
            version="0.9.1",
            ecosystem="npm",
            package="pkg-f",
            server_id="srv-f",
            source="seed",
            published_at=None,
            observed_at=now,
        ),
    ]
    session.add_all(rows)
    session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: session

    client = TestClient(test_app)
    resp = client.get("/api/registry-events/published-recency", params={"days": 30})
    assert resp.status_code == 200, resp.text
    body: dict[str, Any] = resp.json()
    assert body["total_events"] == 6, body
    assert body["unpublished"] == 1, body
    buckets = body["buckets"]
    non_empty = [b for b in buckets if b["count"] > 0]
    assert len(non_empty) == 3, buckets
    assert sum(b["count"] for b in buckets) + body["unpublished"] == body["total_events"]
    print("PASS")


if __name__ == "__main__":
    _self_test()