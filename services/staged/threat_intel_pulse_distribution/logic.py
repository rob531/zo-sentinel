"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real threat-intelligence references through the application ORM.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def get_pulse_distribution(db: Session) -> Dict[str, Any]:
    """Return the indicator mix grouped by threat-intelligence pulse."""
    pulse_rows = db.execute(
        select(
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            func.count().label("indicator_count"),
            func.count(func.distinct(ThreatIntelRef.indicator_type)).label(
                "distinct_indicator_types"
            ),
            func.max(ThreatIntelRef.fetched_at).label("last_fetched_at"),
        )
        .group_by(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name)
        .order_by(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name)
    ).all()

    pulses = [
        {
            "pulse_id": pulse_id,
            "pulse_name": pulse_name,
            "indicator_count": int(indicator_count),
            "distinct_indicator_types": int(distinct_indicator_types),
            "last_fetched_at": last_fetched_at,
        }
        for pulse_id, pulse_name, indicator_count, distinct_indicator_types, last_fetched_at in pulse_rows
    ]

    indicator_types = [
        indicator_type
        for (indicator_type,) in db.execute(
            select(ThreatIntelRef.indicator_type)
            .distinct()
            .order_by(ThreatIntelRef.indicator_type)
        ).all()
        if indicator_type is not None
    ]

    aggregator_row_count = int(
        db.execute(
            select(func.count())
            .select_from(ThreatIntelRef)
            .where(ThreatIntelRef.is_aggregator.is_(True))
        ).scalar_one()
    )

    return {
        "pulses": pulses,
        "indicator_types": indicator_types,
        "aggregator_row_count": aggregator_row_count,
    }


def get_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service's distribution query."""
    return get_pulse_distribution(db)


def pulse_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service's distribution query."""
    return get_pulse_distribution(db)


def get_threat_intel_pulse_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service's distribution query."""
    return get_pulse_distribution(db)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    Base.metadata.create_all(test_engine)

    with TestSession() as db:
        db.add_all(
            [
                ThreatIntelRef(
                    id=1,
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    is_aggregator=False,
                    source="test",
                    source_url="https://example.test/a",
                    fetched_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
                ThreatIntelRef(
                    id=2,
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    is_aggregator=True,
                    source="test",
                    source_url="https://example.test/a",
                    fetched_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                ),
                ThreatIntelRef(
                    id=3,
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    pulse_id="pulse-b",
                    pulse_name="Pulse B",
                    pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    is_aggregator=False,
                    source="test",
                    source_url="https://example.test/b",
                    fetched_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
                ),
                ThreatIntelRef(
                    id=4,
                    indicator_type="domain",
                    indicator_value="example.test/b",
                    pulse_id="pulse-b",
                    pulse_name="Pulse B",
                    pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    is_aggregator=False,
                    source="test",
                    source_url="https://example.test/b",
                    fetched_at=datetime(2024, 1, 5, tzinfo=timezone.utc),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/threat-intel/pulse-distribution")
    def pulse_distribution_endpoint(db: Session = Depends(get_session)):
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            **get_pulse_distribution(db),
        }

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get("/api/threat-intel/pulse-distribution")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["pulses"]) == 2
        assert sum(pulse["indicator_count"] for pulse in payload["pulses"]) == 4
        assert "ip" in payload["indicator_types"]
        assert payload["aggregator_row_count"] == 1

    print("PASS")