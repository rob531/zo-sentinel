"""Logic for threat intelligence pulse age distribution."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ThreatIntelRef


_BUCKETS = ("0", "1-7", "8-30", "31-90", "91+")


def _bucket_for_age(age_days: int) -> str:
    if age_days <= 0:
        return "0"
    if age_days <= 7:
        return "1-7"
    if age_days <= 30:
        return "8-30"
    if age_days <= 90:
        return "31-90"
    return "91+"


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def get_age_distribution(db: Session, days: int = 30) -> Dict[str, object]:
    """Return pulse age buckets for rows within the requested day window."""
    window_days = max(0, int(days))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(days=window_days)

    rows = db.execute(
        select(ThreatIntelRef.pulse_created, ThreatIntelRef.pulse_id)
        .where(ThreatIntelRef.pulse_created.is_not(None))
        .where(ThreatIntelRef.pulse_created >= cutoff)
        .where(ThreatIntelRef.pulse_created <= now)
    ).all()

    counts: Dict[str, int] = {bucket: 0 for bucket in _BUCKETS}
    pulse_ids = set()

    for pulse_created, pulse_id in rows:
        created = _utc_naive(pulse_created)
        age_days = max(0, (now - created).days)
        counts[_bucket_for_age(age_days)] += 1
        if pulse_id is not None:
            pulse_ids.add(pulse_id)

    buckets: List[Dict[str, object]] = [
        {"bucket": bucket, "count": counts[bucket]} for bucket in _BUCKETS
    ]
    return {
        "days": window_days,
        "buckets": buckets,
        "total": sum(counts.values()),
        "distinct_pulses": len(pulse_ids),
    }


get_pulse_age_distribution = get_age_distribution


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with TestSession() as session:
        session.add_all(
            [
                ThreatIntelRef(
                    id=1,
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-today",
                    pulse_name="today",
                    pulse_created=now - timedelta(hours=1),
                    source="test",
                    source_url="https://example.test/today",
                ),
                ThreatIntelRef(
                    id=2,
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="pulse-three-days",
                    pulse_name="three-days",
                    pulse_created=now - timedelta(days=3),
                    source="test",
                    source_url="https://example.test/three-days",
                ),
                ThreatIntelRef(
                    id=3,
                    indicator_type="url",
                    indicator_value="https://example.test/old",
                    pulse_id="pulse-forty-five-days",
                    pulse_name="forty-five-days",
                    pulse_created=now - timedelta(days=45),
                    source="test",
                    source_url="https://example.test/forty-five-days",
                ),
                ThreatIntelRef(
                    id=4,
                    indicator_type="hash",
                    indicator_value="abc123",
                    pulse_id="pulse-two-hundred-days",
                    pulse_name="two-hundred-days",
                    pulse_created=now - timedelta(days=200),
                    source="test",
                    source_url="https://example.test/two-hundred-days",
                ),
                ThreatIntelRef(
                    id=5,
                    indicator_type="ip",
                    indicator_value="192.0.2.5",
                    pulse_id="pulse-null-date",
                    pulse_name="null-date",
                    pulse_created=None,
                    source="test",
                    source_url="https://example.test/null-date",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/threat-intel/pulse-age-distribution")
    def pulse_age_distribution(days: int = 30, db: Session = Depends(get_session)):
        return get_age_distribution(db, days)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/threat-intel/pulse-age-distribution", params={"days": 365}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["distinct_pulses"] == 4
    counts = {item["bucket"]: item["count"] for item in payload["buckets"]}
    assert counts["0"] == 1
    assert counts["1-7"] == 1
    assert counts["31-90"] == 1
    assert counts["91+"] == 1
    print("PASS")