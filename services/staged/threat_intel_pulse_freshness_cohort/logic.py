"""logic.py -- threat-intel pulse freshness cohort computation."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ThreatIntelRef


_AGE_BUCKETS = ("<=1d", "<=7d", "<=30d", "<=90d", ">90d")


def _bucket_counts(db: Session, now: datetime) -> List[Dict[str, object]]:
    """Return reference and distinct-pulse counts for each age bucket."""
    one_day = now - timedelta(days=1)
    seven_days = now - timedelta(days=7)
    thirty_days = now - timedelta(days=30)
    ninety_days = now - timedelta(days=90)

    ranges = {
        "<=1d": (ThreatIntelRef.pulse_created >= one_day,),
        "<=7d": (
            ThreatIntelRef.pulse_created < one_day,
            ThreatIntelRef.pulse_created >= seven_days,
        ),
        "<=30d": (
            ThreatIntelRef.pulse_created < seven_days,
            ThreatIntelRef.pulse_created >= thirty_days,
        ),
        "<=90d": (
            ThreatIntelRef.pulse_created < thirty_days,
            ThreatIntelRef.pulse_created >= ninety_days,
        ),
        ">90d": (ThreatIntelRef.pulse_created < ninety_days,),
    }

    output: List[Dict[str, object]] = []
    for bucket in _AGE_BUCKETS:
        row = db.execute(
            select(
                func.count(),
                func.count(func.distinct(ThreatIntelRef.pulse_id)),
            ).where(*ranges[bucket])
        ).one()
        output.append({"bucket": bucket, "refs": int(row[0]), "pulses": int(row[1])})

    unknown = db.execute(
        select(
            func.count(),
            func.count(func.distinct(ThreatIntelRef.pulse_id)),
        ).where(ThreatIntelRef.pulse_created.is_(None))
    ).one()
    if int(unknown[0]):
        output.append(
            {"bucket": "unknown", "refs": int(unknown[0]), "pulses": int(unknown[1])}
        )

    return output


def get_pulse_freshness(db: Session) -> Dict[str, object]:
    """Compute freshness buckets and source-level pulse counts."""
    now = datetime.utcnow()

    total = db.execute(
        select(
            func.count(),
            func.count(func.distinct(ThreatIntelRef.pulse_id)),
        )
    ).one()

    by_source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(),
            func.count(func.distinct(ThreatIntelRef.pulse_id)),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()

    aggregator = db.execute(
        select(func.count()).where(ThreatIntelRef.is_aggregator.is_(True))
    ).scalar_one()

    by_source = [
        {
            "source": source or "unknown",
            "refs": int(refs),
            "pulses": int(pulses),
        }
        for source, refs, pulses in by_source_rows
    ]

    return {
        "total_refs": int(total[0]),
        "distinct_pulses": int(total[1]),
        "by_age_bucket": _bucket_counts(db, now),
        "by_source": by_source,
        "aggregator_refs": int(aggregator or 0),
    }


def pulse_freshness_cohort(db: Session) -> Dict[str, object]:
    """Compatibility alias for the cohort computation."""
    return get_pulse_freshness(db)


if __name__ == "__main__":
    from sqlalchemy import create_engine

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(engine)

    now = datetime.utcnow()
    with Session(engine) as session:
        session.add_all(
            [
                ThreatIntelRef(
                    id=1,
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    pulse_created=now - timedelta(days=2),
                    is_aggregator=False,
                    source="alpha",
                    source_url="https://alpha.example/pulse-a",
                    fetched_at=now,
                ),
                ThreatIntelRef(
                    id=2,
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    pulse_created=now - timedelta(days=2),
                    is_aggregator=True,
                    source="alpha",
                    source_url="https://alpha.example/pulse-a",
                    fetched_at=now,
                ),
                ThreatIntelRef(
                    id=3,
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    pulse_id="pulse-b",
                    pulse_name="Pulse B",
                    pulse_created=now - timedelta(days=10),
                    is_aggregator=False,
                    source="beta",
                    source_url="https://beta.example/pulse-b",
                    fetched_at=now,
                ),
                ThreatIntelRef(
                    id=4,
                    indicator_type="domain",
                    indicator_value="example.org",
                    pulse_id="pulse-b",
                    pulse_name="Pulse B",
                    pulse_created=now - timedelta(days=40),
                    is_aggregator=False,
                    source="beta",
                    source_url="https://beta.example/pulse-b",
                    fetched_at=now,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with Session(engine) as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/threat-intel/pulse-freshness")
    def pulse_freshness_endpoint(db: Session = Depends(get_session)):
        return get_pulse_freshness(db)

    with TestClient(test_app) as client:
        response = client.get("/api/threat-intel/pulse-freshness")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_refs"] == 4
        assert payload["distinct_pulses"] == 2
        assert len(payload["by_age_bucket"]) >= 2
        assert any(
            row["source"] == "alpha" and row["refs"] == 2
            for row in payload["by_source"]
        )

    print("PASS")