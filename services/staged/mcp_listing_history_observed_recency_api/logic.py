"""logic.py -- observed listing recency computations over the real app data layer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


_BUCKETS = ("0-1d", "1-7d", "7-30d", "30-90d", "90d+")


def _utc_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _bucket_for(age_seconds: float) -> str:
    if age_seconds < 86400:
        return "0-1d"
    if age_seconds < 7 * 86400:
        return "1-7d"
    if age_seconds < 30 * 86400:
        return "7-30d"
    if age_seconds < 90 * 86400:
        return "30-90d"
    return "90d+"


def observed_recency(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return listing observation counts grouped into fixed age windows."""
    requested_days = int(days)
    now = datetime.now(timezone.utc)

    rows = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.lane,
            McpListingHistory.observed_at,
        )
    ).all()

    counts = {name: 0 for name in _BUCKETS}
    servers = {name: set() for name in _BUCKETS}
    lanes = {name: {} for name in _BUCKETS}

    for server_id, lane, observed_at in rows:
        if observed_at is None:
            continue
        age_seconds = max(0.0, (now - _utc_timestamp(observed_at)).total_seconds())
        bucket = _bucket_for(age_seconds)
        counts[bucket] += 1
        servers[bucket].add(server_id)
        lane_name = lane or "unknown"
        lanes[bucket][lane_name] = lanes[bucket].get(lane_name, 0) + 1

    result_buckets: List[Dict[str, Any]] = []
    for name in _BUCKETS:
        result_buckets.append(
            {
                "window": name,
                "count": counts[name],
                "servers": len(servers[name]),
                "lanes": [
                    {"lane": lane, "count": lane_count}
                    for lane, lane_count in sorted(lanes[name].items())
                ],
            }
        )

    return {
        "days": requested_days,
        "total": sum(counts.values()),
        "buckets": result_buckets,
    }


def compute_observed_recency(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the observed-recency computation."""
    return observed_recency(db, days)


def get_observed_recency(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the observed-recency computation."""
    return observed_recency(db, days)


def listing_observed_recency(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the observed-recency computation."""
    return observed_recency(db, days)


if __name__ == "__main__":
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
    McpListingHistory.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine)()

    now = datetime.now(timezone.utc)
    seed_rows = [
        McpListingHistory(
            server_id="server-0d",
            listing_sha256="sha-0d",
            name="recent",
            lane="alpha",
            changed_fields="",
            observed_at=now - timedelta(hours=1),
        ),
        McpListingHistory(
            server_id="server-2d",
            listing_sha256="sha-2d",
            name="two days",
            lane="beta",
            changed_fields="",
            observed_at=now - timedelta(days=2),
        ),
        McpListingHistory(
            server_id="server-20d",
            listing_sha256="sha-20d",
            name="twenty days",
            lane="alpha",
            changed_fields="",
            observed_at=now - timedelta(days=20),
        ),
        McpListingHistory(
            server_id="server-200d",
            listing_sha256="sha-200d",
            name="old",
            lane="beta",
            changed_fields="",
            observed_at=now - timedelta(days=200),
        ),
    ]
    testing_session.add_all(seed_rows)
    testing_session.commit()

    test_app = FastAPI()

    def override_get_session():
        yield testing_session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/listing/observed-recency")
    def read_observed_recency(
        days: int = 30,
        db: Session = Depends(get_session),
    ):
        return observed_recency(db, days)

    response = TestClient(test_app).get("/api/listing/observed-recency")
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["buckets"]) == 5
    assert payload["buckets"][0]["count"] == 1
    assert payload["buckets"][4]["count"] == 1
    print("PASS")