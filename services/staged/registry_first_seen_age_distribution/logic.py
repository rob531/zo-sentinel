"""logic.py -- registry first-seen age distribution service logic."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BUCKET_LABELS = (
    "0-1d",
    "1-7d",
    "7-30d",
    "30-90d",
    "90-365d",
    "365d+",
    "unknown",
)


def _utc_datetime(value: datetime) -> datetime:
    """Normalize database datetimes to UTC-aware datetimes."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _isoformat(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()


def _bucket_for_age(age_days: float) -> str:
    if age_days <= 1:
        return "0-1d"
    if age_days <= 7:
        return "1-7d"
    if age_days <= 30:
        return "7-30d"
    if age_days <= 90:
        return "30-90d"
    if age_days <= 365:
        return "90-365d"
    return "365d+"


def first_seen_age_distribution(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Build the age distribution and per-source summary for the registry."""
    reference_time = _utc_datetime(now or datetime.now(timezone.utc))
    rows = db.execute(
        select(McpServerRegistry.first_seen, McpServerRegistry.registry_source)
    ).all()

    counts: Dict[str, int] = {label: 0 for label in BUCKET_LABELS}
    source_counts: Dict[str, int] = {}
    source_oldest: Dict[str, datetime] = {}

    for first_seen, registry_source in rows:
        source = registry_source if registry_source is not None else "unknown"
        source_counts[source] = source_counts.get(source, 0) + 1

        if first_seen is None:
            counts["unknown"] += 1
            continue

        normalized_first_seen = _utc_datetime(first_seen)
        age_days = max(
            0.0,
            (reference_time - normalized_first_seen).total_seconds() / 86400.0,
        )
        counts[_bucket_for_age(age_days)] += 1

        previous_oldest = source_oldest.get(source)
        if previous_oldest is None or normalized_first_seen < previous_oldest:
            source_oldest[source] = normalized_first_seen

    by_source: List[Dict[str, Any]] = [
        {
            "registry_source": source,
            "count": count,
            "oldest_first_seen": _isoformat(source_oldest.get(source)),
        }
        for source, count in sorted(source_counts.items())
    ]

    return {
        "generated_at": reference_time.isoformat(),
        "total_servers": len(rows),
        "buckets": [
            {"bucket": label, "count": counts[label]} for label in BUCKET_LABELS
        ],
        "by_source": by_source,
    }


def get_first_seen_age_distribution(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Alias used by the service router."""
    return first_seen_age_distribution(db, now=now)


def get_age_distribution(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Alias retained for router and contract compatibility."""
    return first_seen_age_distribution(db, now=now)


def build_first_seen_age_distribution(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Alias retained for router and contract compatibility."""
    return first_seen_age_distribution(db, now=now)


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
    McpServerRegistry.__table__.create(engine, checkfirst=True)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        current_time = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-now",
                    name="now",
                    registry_source="test",
                    first_seen=current_time,
                ),
                McpServerRegistry(
                    server_id="self-test-10-days",
                    name="ten-days",
                    registry_source="test",
                    first_seen=current_time - timedelta(days=10),
                ),
                McpServerRegistry(
                    server_id="self-test-400-days",
                    name="four-hundred-days",
                    registry_source="test",
                    first_seen=current_time - timedelta(days=400),
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()

        @test_app.get("/api/registry/first-seen-age-distribution")
        def test_endpoint(db: Session = Depends(get_session)):
            return first_seen_age_distribution(db)

        def override_get_session():
            yield session

        test_app.dependency_overrides[get_session] = override_get_session

        with TestClient(test_app) as client:
            response = client.get("/api/registry/first-seen-age-distribution")
            assert response.status_code == 200
            payload = response.json()
            assert payload["total_servers"] == 3
            bucket_counts = {
                item["bucket"]: item["count"] for item in payload["buckets"]
            }
            assert bucket_counts["0-1d"] == 1
            assert all(label in bucket_counts for label in BUCKET_LABELS)

    print("PASS")