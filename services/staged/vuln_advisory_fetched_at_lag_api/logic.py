from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalise_feed(feed: Optional[str]) -> Optional[str]:
    if feed is None:
        return None
    feed = feed.strip()
    return feed or None


def fetched_lag_report(
    db: Session,
    feed: Optional[str] = None,
    days: int = 30,
) -> Dict[str, object]:
    """Return advisory freshness buckets calculated from persisted advisories."""
    feed = _normalise_feed(feed)
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 30
    days = max(1, min(365, days))

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    statement = select(
        VulnAdvisory.id,
        VulnAdvisory.feed,
        VulnAdvisory.published_at,
        VulnAdvisory.fetched_at,
    ).where(VulnAdvisory.published_at >= cutoff)
    if feed is not None:
        statement = statement.where(VulnAdvisory.feed == feed)

    rows = db.execute(statement).all()
    grouped: Dict[tuple[str, str], List[float]] = defaultdict(list)
    stale_count = 0

    for row in rows:
        if row.published_at is None or row.fetched_at is None:
            continue

        published_at = _as_utc(row.published_at)
        fetched_at = _as_utc(row.fetched_at)
        lag_hours = (fetched_at - published_at).total_seconds() / 3600.0
        bucket = published_at.strftime("%Y-%m-%d")
        group_key = (row.feed or "unknown", bucket)
        grouped[group_key].append(lag_hours)
        if lag_hours > 72.0:
            stale_count += 1

    buckets: List[Dict[str, object]] = []
    for (row_feed, bucket), lags in sorted(grouped.items()):
        buckets.append(
            {
                "bucket": f"{row_feed}:{bucket}",
                "advisory_count": len(lags),
                "avg_lag_hours": float(sum(lags) / len(lags)),
            }
        )

    return {
        "feed": feed or "all",
        "days": days,
        "buckets": buckets,
        "stale_count": int(stale_count),
    }


def get_fetched_lag_report(
    db: Session,
    feed: Optional[str] = None,
    days: int = 30,
) -> Dict[str, object]:
    """Compatibility alias for callers using the service operation name."""
    return fetched_lag_report(db, feed=feed, days=days)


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
    VulnAdvisory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    local_db = SessionLocal()
    local_db.add_all(
        [
            VulnAdvisory(
                id=1001,
                feed="alpha",
                source_url="https://example.test/alpha/1",
                published_at=datetime.now(timezone.utc) - timedelta(days=1),
                fetched_at=datetime.now(timezone.utc) - timedelta(days=1, hours=-1),
            ),
            VulnAdvisory(
                id=1002,
                feed="alpha",
                source_url="https://example.test/alpha/2",
                published_at=datetime.now(timezone.utc) - timedelta(days=2),
                fetched_at=datetime.now(timezone.utc) - timedelta(days=2, hours=-100),
            ),
            VulnAdvisory(
                id=1003,
                feed="beta",
                source_url="https://example.test/beta/1",
                published_at=datetime.now(timezone.utc) - timedelta(days=3),
                fetched_at=datetime.now(timezone.utc) - timedelta(days=3, hours=-2),
            ),
        ]
    )
    local_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/vuln/advisories/fetched-lag")
    def fetched_lag_endpoint(
        feed: Optional[str] = None,
        days: int = 30,
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return fetched_lag_report(db, feed=feed, days=days)

    def override_get_session():
        yield local_db

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get(
        "/api/vuln/advisories/fetched-lag",
        params={"days": 30},
    )
    assert response.status_code == 200
    payload = response.json()
    assert "feed" in payload
    assert "buckets" in payload
    assert payload["stale_count"] == 1
    assert any(bucket["advisory_count"] == 1 for bucket in payload["buckets"])
    assert any(
        abs(bucket["avg_lag_hours"] - 1.0) < 0.01
        for bucket in payload["buckets"]
    )
    assert any(
        abs(bucket["avg_lag_hours"] - 100.0) < 0.01
        for bucket in payload["buckets"]
    )
    print("PASS")