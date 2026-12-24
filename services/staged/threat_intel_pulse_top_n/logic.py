"""Logic for the threat intelligence pulse top-N service."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def pulse_top(db: Session, limit: int) -> List[Dict[str, Any]]:
    """Return pulses ranked by indicator count."""
    rows = db.execute(
        select(
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            func.count(ThreatIntelRef.id),
            func.count(func.distinct(ThreatIntelRef.indicator_type)),
            func.max(ThreatIntelRef.is_aggregator),
            func.max(ThreatIntelRef.pulse_created),
        )
        .group_by(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name)
        .order_by(
            func.count(ThreatIntelRef.id).desc(),
            func.max(ThreatIntelRef.pulse_created).desc(),
            ThreatIntelRef.pulse_id,
        )
    ).all()

    try:
        normalized_limit = max(0, int(limit))
    except (TypeError, ValueError):
        normalized_limit = 0

    pulses: List[Dict[str, Any]] = []
    for pulse_id, pulse_name, indicator_count, indicator_types, has_aggregator, newest in rows[:normalized_limit]:
        pulses.append(
            {
                "pulse_id": _as_text(pulse_id),
                "pulse_name": _as_text(pulse_name),
                "indicator_count": int(indicator_count or 0),
                "indicator_types": int(indicator_types or 0),
                "has_aggregator": bool(has_aggregator),
                "newest_pulse_created": _as_text(newest),
            }
        )
    return pulses


def pulse_top_response(db: Session, limit: int) -> Dict[str, Any]:
    """Return the complete pulse-top response payload."""
    pulses = pulse_top(db, limit)
    return {
        "limit": max(0, int(limit)),
        "total_pulses": len(pulses),
        "pulses": pulses,
    }


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import FastAPI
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()

    @test_app.get("/api/intel/pulse-top")
    def pulse_top_route(limit: int = 10, session=__import__("fastapi").Depends(get_session)):
        return pulse_top_response(session, limit)

    test_app.dependency_overrides[get_session] = override_session

    session = TestingSession()
    try:
        now = datetime.utcnow()
        session.add_all(
            [
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    pulse_created=now,
                    is_aggregator=True,
                    source="test",
                    source_url="https://example.test/a1",
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    pulse_created=now,
                    is_aggregator=False,
                    source="test",
                    source_url="https://example.test/a2",
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    pulse_created=now,
                    is_aggregator=False,
                    source="test",
                    source_url="https://example.test/a3",
                ),
                ThreatIntelRef(
                    indicator_type="url",
                    indicator_value="https://example.test/b",
                    pulse_id="pulse-b",
                    pulse_name="Pulse B",
                    pulse_created=now,
                    is_aggregator=False,
                    source="test",
                    source_url="https://example.test/b1",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    with TestClient(test_app) as client:
        response = client.get("/api/intel/pulse-top", params={"limit": 10})
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_pulses"] == 2
        assert payload["pulses"][0]["indicator_count"] == 3
        assert payload["pulses"][0]["indicator_types"] == 2
        assert payload["pulses"][0]["has_aggregator"] is True
        assert payload["pulses"][1]["indicator_count"] == 1

    print("PASS")