"""Logic for the threat-intel aggregator flag mix service."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def get_aggregator_flag_mix(db: Session) -> list[dict[str, Any]]:
    """Count threat-intel rows in aggregator and non-aggregator groups."""
    rows = db.execute(
        select(
            ThreatIntelRef.is_aggregator,
            func.sum(
                case((ThreatIntelRef.is_aggregator, 1), else_=0)
            ).label("indicators"),
            func.count(
                func.distinct(ThreatIntelRef.indicator_value)
            ).label("distinct_values"),
            func.count(func.distinct(ThreatIntelRef.source)).label("sources"),
            func.max(ThreatIntelRef.pulse_created).label("latest_pulse_created"),
        )
        .group_by(ThreatIntelRef.is_aggregator)
        .order_by(ThreatIntelRef.is_aggregator)
    ).all()

    return [
        {
            "is_aggregator": bool(is_aggregator),
            "indicators": int(indicators or 0),
            "distinct_values": int(distinct_values or 0),
            "sources": int(sources or 0),
            "latest_pulse_created": latest_pulse_created,
        }
        for is_aggregator, indicators, distinct_values, sources, latest_pulse_created in rows
    ]


aggregator_flag_mix = get_aggregator_flag_mix
get_threat_intel_aggregator_flag_mix = get_aggregator_flag_mix
threat_intel_aggregator_flag_mix = get_aggregator_flag_mix


if __name__ == "__main__":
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
    ThreatIntelRef.__table__.create(bind=engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    testing_session.add_all(
        [
            ThreatIntelRef(
                fetched_at=datetime(2026, 1, 1, 0, 0, 0),
                indicator_type="ip",
                indicator_value="192.0.2.1",
                is_aggregator=True,
                pulse_created=datetime(2026, 1, 3, 0, 0, 0),
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                source="source-a",
                source_url="https://example.test/1",
            ),
            ThreatIntelRef(
                fetched_at=datetime(2026, 1, 2, 0, 0, 0),
                indicator_type="domain",
                indicator_value="example.test",
                is_aggregator=True,
                pulse_created=datetime(2026, 1, 4, 0, 0, 0),
                pulse_id="pulse-2",
                pulse_name="Pulse Two",
                source="source-b",
                source_url="https://example.test/2",
            ),
            ThreatIntelRef(
                fetched_at=datetime(2026, 1, 3, 0, 0, 0),
                indicator_type="ip",
                indicator_value="192.0.2.2",
                is_aggregator=False,
                pulse_created=datetime(2026, 1, 5, 0, 0, 0),
                pulse_id="pulse-3",
                pulse_name="Pulse Three",
                source="source-a",
                source_url="https://example.test/3",
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()

    @test_app.get("/api/threat-intel/aggregator-flag-mix")
    def aggregator_flag_mix_endpoint(db: Session = __import__("fastapi").Depends(get_session)):
        return {"groups": get_aggregator_flag_mix(db)}

    def override_get_session():
        yield testing_session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/threat-intel/aggregator-flag-mix"
    )
    assert response.status_code == 200
    groups = response.json()["groups"]
    assert len(groups) == 2
    aggregator_group = next(
        group for group in groups if group["is_aggregator"] is True
    )
    assert aggregator_group["indicators"] == 2
    print("PASS")