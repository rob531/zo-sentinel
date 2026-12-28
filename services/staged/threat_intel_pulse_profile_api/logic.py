"""Threat-intel pulse-profile data and aggregation logic."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Tuple

from fastapi import Depends, FastAPI
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def get_pulse_profile(db: Session) -> Dict[str, Any]:
    """Aggregate threat-intel references by pulse identifier and name."""
    pulse_rows = db.execute(
        select(
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            func.count(ThreatIntelRef.id).label("indicator_count"),
            func.sum(
                case(
                    (ThreatIntelRef.is_aggregator.is_(True), 1),
                    else_=0,
                )
            ).label("aggregator_count"),
            func.min(ThreatIntelRef.pulse_created).label("first_pulse_created_at"),
            func.max(ThreatIntelRef.pulse_created).label("last_pulse_created_at"),
            func.max(ThreatIntelRef.fetched_at).label("last_fetched_at"),
        )
        .group_by(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name)
        .order_by(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name)
    ).all()

    type_rows = db.execute(
        select(
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            ThreatIntelRef.indicator_type,
        )
        .where(ThreatIntelRef.indicator_type.is_not(None))
        .group_by(
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            ThreatIntelRef.indicator_type,
        )
    ).all()

    indicator_types: Dict[Tuple[Any, Any], List[str]] = {}
    for pulse_id, pulse_name, indicator_type in type_rows:
        key = (pulse_id, pulse_name)
        indicator_types.setdefault(key, []).append(str(indicator_type))

    pulses: List[Dict[str, Any]] = []
    for row in pulse_rows:
        key = (row.pulse_id, row.pulse_name)
        pulses.append(
            {
                "pulse_id": row.pulse_id,
                "pulse_name": row.pulse_name,
                "indicator_count": int(row.indicator_count or 0),
                "aggregator_count": int(row.aggregator_count or 0),
                "indicator_types": sorted(indicator_types.get(key, [])),
                "first_pulse_created_at": row.first_pulse_created_at,
                "last_pulse_created_at": row.last_pulse_created_at,
                "last_fetched_at": row.last_fetched_at,
            }
        )

    return {"pulses": pulses, "total_pulses": len(pulses)}


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-test-1",
                    pulse_name="Test Pulse One",
                    pulse_created=now,
                    is_aggregator=True,
                    source="test-source",
                    source_url="https://example.test/one",
                    fetched_at=now,
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="pulse-test-1",
                    pulse_name="Test Pulse One",
                    pulse_created=now,
                    is_aggregator=True,
                    source="test-source",
                    source_url="https://example.test/two",
                    fetched_at=now,
                ),
                ThreatIntelRef(
                    indicator_type="url",
                    indicator_value="https://example.test/path",
                    pulse_id="pulse-test-1",
                    pulse_name="Test Pulse One",
                    pulse_created=now,
                    is_aggregator=False,
                    source="test-source",
                    source_url="https://example.test/three",
                    fetched_at=now,
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    pulse_id="pulse-test-2",
                    pulse_name="Test Pulse Two",
                    pulse_created=now,
                    is_aggregator=False,
                    source="test-source",
                    source_url="https://example.test/four",
                    fetched_at=now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/threat-intel/pulse-profile")
    def pulse_profile(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return get_pulse_profile(db)

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session
    response = TestClient(test_app).get("/api/threat-intel/pulse-profile")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["pulses"]) == 2
    first_pulse = payload["pulses"][0]
    assert first_pulse["indicator_count"] == 3
    assert first_pulse["aggregator_count"] == 2
    assert first_pulse["indicator_types"]
    print("PASS")


if __name__ == "__main__":
    _self_test()