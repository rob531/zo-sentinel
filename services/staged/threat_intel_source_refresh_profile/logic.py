"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _timestamp_string(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def get_source_refresh_profile(db: Session) -> Dict[str, Any]:
    """Build source-level threat intelligence refresh statistics."""
    rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(ThreatIntelRef.id),
            func.count(func.distinct(ThreatIntelRef.indicator_type)),
            func.count(func.distinct(ThreatIntelRef.pulse_id)),
            func.sum(
                case(
                    (ThreatIntelRef.is_aggregator.is_(True), 1),
                    else_=0,
                )
            )
            > 0,
            func.max(ThreatIntelRef.fetched_at),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()

    sources: List[Dict[str, Any]] = []
    for source, row_count, indicator_types, pulses, has_aggregator, latest_fetched_at in rows:
        sources.append(
            {
                "source": str(source),
                "rows": int(row_count),
                "indicator_types": int(indicator_types),
                "pulses": int(pulses),
                "has_aggregator": bool(has_aggregator),
                "latest_fetched_at": _timestamp_string(latest_fetched_at),
            }
        )

    return {"sources": sources, "source_count": len(sources)}


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, class_=Session)

    with TestSession() as session:
        session.add_all(
            [
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.com",
                    pulse_id="pulse-a",
                    pulse_name="Pulse A",
                    source="source-a",
                    source_url="https://source-a.example/ref/1",
                    is_aggregator=True,
                    fetched_at=datetime(2024, 1, 2, 3, 4, 5),
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-b",
                    pulse_name="Pulse B",
                    source="source-a",
                    source_url="https://source-a.example/ref/2",
                    is_aggregator=False,
                    fetched_at=datetime(2024, 1, 3, 3, 4, 5),
                ),
                ThreatIntelRef(
                    indicator_type="hash",
                    indicator_value="abc123",
                    pulse_id="pulse-c",
                    pulse_name="Pulse C",
                    source="source-b",
                    source_url="https://source-b.example/ref/1",
                    is_aggregator=False,
                    fetched_at=datetime(2024, 1, 4, 3, 4, 5),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/threat-intel/source-refresh-profile")
    def source_refresh_profile(db: Session = Depends(get_session)):
        return get_source_refresh_profile(db)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/threat-intel/source-refresh-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["source_count"] == 2
    source_a = next(item for item in payload["sources"] if item["source"] == "source-a")
    assert source_a["rows"] == 2
    assert source_a["indicator_types"] == 2
    print("PASS")