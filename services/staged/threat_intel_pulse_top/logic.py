"""logic.py -- threat intelligence pulse aggregation over the real application data."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def top_pulses(db: Session) -> Dict[str, Any]:
    """Aggregate threat-intelligence references into pulse-level counts."""
    pulse_key = func.coalesce(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name)

    rows = db.execute(
        select(
            pulse_key.label("pulse_key"),
            func.min(ThreatIntelRef.pulse_id).label("pulse_id"),
            func.min(ThreatIntelRef.pulse_name).label("pulse_name"),
            func.count().label("refs"),
            func.count(func.distinct(ThreatIntelRef.indicator_type)).label(
                "indicator_types"
            ),
            func.count(func.distinct(ThreatIntelRef.indicator_value)).label(
                "indicators"
            ),
            func.max(ThreatIntelRef.pulse_created).label("latest_pulse_created"),
            func.count(func.distinct(ThreatIntelRef.source)).label("sources"),
        )
        .group_by(pulse_key)
        .order_by(func.max(ThreatIntelRef.pulse_created).desc(), pulse_key.asc())
    ).all()

    pulses: List[Dict[str, Any]] = []
    for row in rows:
        pulses.append(
            {
                "pulse_id": row.pulse_id,
                "pulse_name": row.pulse_name,
                "refs": int(row.refs),
                "indicator_types": int(row.indicator_types),
                "indicators": int(row.indicators),
                "latest_pulse_created": row.latest_pulse_created,
                "sources": int(row.sources),
            }
        )

    return {"total_pulses": len(pulses), "pulses": pulses}


def get_top_pulses(db: Session) -> Dict[str, Any]:
    """Compatibility alias for consumers that use the get_* naming convention."""
    return top_pulses(db)


def compute_top_pulses(db: Session) -> Dict[str, Any]:
    """Compatibility alias for consumers that use the compute_* naming convention."""
    return top_pulses(db)


def aggregate_top_pulses(db: Session) -> Dict[str, Any]:
    """Compatibility alias for consumers that use the aggregate_* naming convention."""
    return top_pulses(db)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as db:
        db.add_all(
            [
                ThreatIntelRef(
                    fetched_at=datetime.now(timezone.utc),
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    is_aggregator=False,
                    pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    source="source-a",
                    source_url="https://example.test/a1",
                ),
                ThreatIntelRef(
                    fetched_at=datetime.now(timezone.utc),
                    indicator_type="domain",
                    indicator_value="example.test",
                    is_aggregator=False,
                    pulse_created=datetime(2024, 1, 2, tzinfo=timezone.utc),
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    source="source-b",
                    source_url="https://example.test/a2",
                ),
                ThreatIntelRef(
                    fetched_at=datetime.now(timezone.utc),
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    is_aggregator=False,
                    pulse_created=datetime(2024, 1, 3, tzinfo=timezone.utc),
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    source="source-a",
                    source_url="https://example.test/a3",
                ),
                ThreatIntelRef(
                    fetched_at=datetime.now(timezone.utc),
                    indicator_type="hash",
                    indicator_value="abc123",
                    is_aggregator=False,
                    pulse_created=datetime(2024, 1, 4, tzinfo=timezone.utc),
                    pulse_id="pulse-b",
                    pulse_name="Pulse B",
                    source="source-c",
                    source_url="https://example.test/b1",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app = FastAPI()

    @that_app.get("/api/threat-intel/top-pulses")
    def read_top_pulses(db: Session = Depends(get_session)):
        return top_pulses(db)

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/threat-intel/top-pulses")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_pulses"] == 2
        assert len(payload["pulses"]) == 2
        pulse_a = next(pulse for pulse in payload["pulses"] if pulse["pulse_id"] == "pulse-a")
        assert pulse_a["refs"] == 3
        assert pulse_a["indicator_types"] == 2
        assert pulse_a["indicators"] == 3
        assert pulse_a["sources"] == 2

    print("PASS")