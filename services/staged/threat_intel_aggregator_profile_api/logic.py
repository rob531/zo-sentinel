"""Data and computation layer for the threat-intel aggregator profile service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def aggregator_profile(db: Session) -> Dict[str, Any]:
    """Build the threat-intel aggregator profile from the real data layer."""
    total_refs = int(
        db.execute(select(func.count()).select_from(ThreatIntelRef)).scalar_one()
    )
    aggregator_refs = int(
        db.execute(
            select(func.count())
            .select_from(ThreatIntelRef)
            .where(ThreatIntelRef.is_aggregator.is_(True))
        ).scalar_one()
    )
    direct_refs = total_refs - aggregator_refs

    indicator_rows = db.execute(
        select(ThreatIntelRef.indicator_type, func.count())
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(ThreatIntelRef.indicator_type)
    ).all()
    indicator_types: List[Dict[str, Any]] = [
        {"indicator_type": indicator_type, "count": int(count)}
        for indicator_type, count in indicator_rows
    ]

    pulse_rows = db.execute(
        select(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name, func.count())
        .group_by(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name)
        .order_by(ThreatIntelRef.pulse_id, ThreatIntelRef.pulse_name)
    ).all()
    pulses: List[Dict[str, Any]] = [
        {"pulse_id": pulse_id, "pulse_name": pulse_name, "count": int(count)}
        for pulse_id, pulse_name, count in pulse_rows
    ]

    source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(),
            func.max(ThreatIntelRef.fetched_at),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()
    sources: List[Dict[str, Any]] = [
        {
            "source": source,
            "count": int(count),
            "latest_fetched_at": latest_fetched_at,
        }
        for source, count, latest_fetched_at in source_rows
    ]

    distinct_pulses = int(
        db.execute(
            select(func.count(func.distinct(ThreatIntelRef.pulse_id)))
        ).scalar_one()
    )

    return {
        "total_refs": total_refs,
        "aggregator_refs": aggregator_refs,
        "direct_refs": direct_refs,
        "indicator_types": indicator_types,
        "pulses": pulses,
        "sources": sources,
        "distinct_pulses": distinct_pulses,
    }


def get_aggregator_profile(db: Session) -> Dict[str, Any]:
    """Return the threat-intel aggregator profile."""
    return aggregator_profile(db)


def build_aggregator_profile(db: Session) -> Dict[str, Any]:
    """Return the threat-intel aggregator profile."""
    return aggregator_profile(db)


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    db = SessionLocal()

    db.add_all(
        [
            ThreatIntelRef(
                id=1,
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                is_aggregator=True,
                source="source-a",
                source_url="https://example.test/a",
                fetched_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                is_aggregator=False,
                source="source-a",
                source_url="https://example.test/b",
                fetched_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-2",
                pulse_name="Pulse Two",
                is_aggregator=False,
                source="source-b",
                source_url="https://example.test/c",
                fetched_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/threat-intel/aggregator-profile")
    def profile(db: Session = Depends(get_session)):
        return aggregator_profile(db)

    from fastapi.testclient import TestClient

    response = TestClient(that_app).get("/api/threat-intel/aggregator-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_refs"] == 3
    assert payload["aggregator_refs"] == 1
    assert payload["direct_refs"] == 2
    assert len(payload["indicator_types"]) == 2
    assert sum(item["count"] for item in payload["indicator_types"]) == 3
    assert payload["distinct_pulses"] == 2
    assert len(payload["sources"]) == 2

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()