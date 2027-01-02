"""Data and computation layer for fetched-age advisory buckets."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


BUCKETS = ("0-1d", "1-7d", "7-30d", "30d+")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _bucket_for_age(age: timedelta) -> str:
    if age <= timedelta(days=1):
        return "0-1d"
    if age <= timedelta(days=7):
        return "1-7d"
    if age <= timedelta(days=30):
        return "7-30d"
    return "30d+"


def fetched_age_buckets(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, object]:
    """Return advisory counts grouped by fetched age and severity."""
    reference = _as_utc(now or datetime.now(timezone.utc))
    rows = db.execute(
        select(VulnAdvisory.fetched_at, VulnAdvisory.severity)
    ).all()

    counts = {bucket: 0 for bucket in BUCKETS}
    by_severity: Dict[str, int] = {}
    stale_fetched = 0
    total = 0

    for fetched_at, severity in rows:
        total += 1
        severity_key = severity or "unknown"
        by_severity[severity_key] = by_severity.get(severity_key, 0) + 1

        if fetched_at is None:
            continue

        age = reference - _as_utc(fetched_at)
        counts[_bucket_for_age(age)] += 1
        if age > timedelta(days=30):
            stale_fetched += 1

    return {
        "total": total,
        "buckets": [{"bucket": bucket, "count": counts[bucket]} for bucket in BUCKETS],
        "stale_fetched": stale_fetched,
        "by_severity": by_severity,
    }


def get_fetched_age_buckets(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, object]:
    return fetched_age_buckets(db, now=now)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    reference = datetime.now(timezone.utc)
    testing_session.add_all(
        [
            VulnAdvisory(
                id="age-1h",
                feed="test-feed",
                source_url="https://example.invalid/1",
                severity="high",
                fetched_at=reference - timedelta(hours=1),
            ),
            VulnAdvisory(
                id="age-3d",
                feed="test-feed",
                source_url="https://example.invalid/3",
                severity="medium",
                fetched_at=reference - timedelta(days=3),
            ),
            VulnAdvisory(
                id="age-45d",
                feed="test-feed",
                source_url="https://example.invalid/45",
                severity="critical",
                fetched_at=reference - timedelta(days=45),
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()

    @that_app.get("/api/vuln-advisories/fetched-age-buckets")
    def fetched_age_buckets_endpoint(db: Session = Depends(get_session)):
        return fetched_age_buckets(db)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get(
        "/api/vuln-advisories/fetched-age-buckets"
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert next(
        item["count"] for item in payload["buckets"] if item["bucket"] == "30d+"
    ) == 1
    assert payload["stale_fetched"] == 1
    print("PASS")