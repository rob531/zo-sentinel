"""Logic for registry event published-at recency calculations."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


_BUCKETS = ("0-1d", "2-7d", "8-30d", "31-90d", "90d+")


def _as_utc(value: datetime | date) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)


def published_recency(db: Session, days: int = 90) -> Dict[str, Any]:
    """Return published-at recency buckets for all registry events."""
    published_values = db.execute(
        select(McpRegistryEvent.published_at)
    ).scalars().all()

    counts = {bucket: 0 for bucket in _BUCKETS}
    unpublished = 0
    now = datetime.now(timezone.utc)

    for published_at in published_values:
        if published_at is None:
            unpublished += 1
            continue

        age_days = max(
            0.0,
            (now - _as_utc(published_at)).total_seconds() / 86400.0,
        )
        if age_days <= 1:
            bucket = "0-1d"
        elif age_days <= 7:
            bucket = "2-7d"
        elif age_days <= 30:
            bucket = "8-30d"
        elif age_days <= 90:
            bucket = "31-90d"
        else:
            bucket = "90d+"
        counts[bucket] += 1

    buckets: List[Dict[str, Any]] = [
        {"bucket": bucket, "count": counts[bucket]} for bucket in _BUCKETS
    ]
    return {
        "days": int(days),
        "total_events": len(published_values),
        "unpublished": unpublished,
        "buckets": buckets,
    }


def get_published_recency(db: Session, days: int = 90) -> Dict[str, Any]:
    return published_recency(db, days)


def compute_published_recency(db: Session, days: int = 90) -> Dict[str, Any]:
    return published_recency(db, days)


def published_recency_summary(db: Session, days: int = 90) -> Dict[str, Any]:
    return published_recency(db, days)


if __name__ == "__main__":
    from datetime import timedelta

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
    McpRegistryEvent.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()
    test_now = datetime.now(timezone.utc)

    testing_session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="registry-one",
                version="1.0.0",
                published_at=test_now - timedelta(hours=1),
            ),
            McpRegistryEvent(
                id=2,
                registry_name="registry-two",
                version="1.0.0",
                published_at=test_now - timedelta(hours=2),
            ),
            McpRegistryEvent(
                id=3,
                registry_name="registry-three",
                version="1.0.0",
                published_at=test_now - timedelta(days=5),
            ),
            McpRegistryEvent(
                id=4,
                registry_name="registry-four",
                version="1.0.0",
                published_at=test_now - timedelta(days=5),
            ),
            McpRegistryEvent(
                id=5,
                registry_name="registry-five",
                version="1.0.0",
                published_at=test_now - timedelta(days=45),
            ),
            McpRegistryEvent(
                id=6,
                registry_name="registry-six",
                version="1.0.0",
                published_at=None,
            ),
        ]
    )
    testing_session.commit()

    def override_session():
        yield testing_session

    that_app = FastAPI()

    @that_app.get("/api/registry-events/published-recency")
    def published_recency_endpoint(
        days: int = 90,
        db: Session = Depends(get_session),
    ):
        return published_recency(db, days)

    that_app.dependency_overrides[get_session] = override_session
    response = TestClient(that_app).get(
        "/api/registry-events/published-recency",
        params={"days": 90},
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["days"] == 90
    assert payload["total_events"] == 6
    assert payload["unpublished"] == 1
    non_empty = [bucket for bucket in payload["buckets"] if bucket["count"] > 0]
    assert len(non_empty) == 3
    assert sum(bucket["count"] for bucket in payload["buckets"]) + payload["unpublished"] == payload["total_events"]
    print("PASS")