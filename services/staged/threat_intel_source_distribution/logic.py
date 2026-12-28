"""logic.py -- threat intelligence source distribution computations."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _as_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def threat_intel_source_distribution(db: Session) -> Dict[str, Any]:
    """Compute source, indicator, aggregator, and pulse distributions."""
    source_rows = db.execute(
        select(ThreatIntelRef.source, func.count())
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()

    indicator_rows = db.execute(
        select(ThreatIntelRef.indicator_type, func.count())
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(ThreatIntelRef.indicator_type)
    ).all()

    total = int(db.execute(select(func.count()).select_from(ThreatIntelRef)).scalar() or 0)
    aggregators = int(
        db.execute(
            select(func.count())
            .select_from(ThreatIntelRef)
            .where(ThreatIntelRef.is_aggregator.is_(True))
        ).scalar()
        or 0
    )
    direct = int(
        db.execute(
            select(func.count())
            .select_from(ThreatIntelRef)
            .where(ThreatIntelRef.is_aggregator.is_(False))
        ).scalar()
        or 0
    )

    distinct_pulses = int(
        db.execute(
            select(func.count(func.distinct(ThreatIntelRef.pulse_id)))
        ).scalar()
        or 0
    )

    oldest = db.execute(select(func.min(ThreatIntelRef.pulse_created))).scalar()
    newest = db.execute(select(func.max(ThreatIntelRef.pulse_created))).scalar()

    by_source: List[Dict[str, Any]] = [
        {"source": source or "unknown", "count": int(count)}
        for source, count in source_rows
    ]
    by_indicator_type: List[Dict[str, Any]] = [
        {"indicator_type": indicator_type or "unknown", "count": int(count)}
        for indicator_type, count in indicator_rows
    ]

    return {
        "total": total,
        "by_source": by_source,
        "by_indicator_type": by_indicator_type,
        "aggregators": aggregators,
        "direct": direct,
        "distinct_pulses": distinct_pulses,
        "oldest_pulse": _as_iso(oldest),
        "newest_pulse": _as_iso(newest),
    }


# Keep a concise name available for callers that use the service name directly.
compute_distribution = threat_intel_source_distribution
get_threat_intel_source_distribution = threat_intel_source_distribution


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestingSession()

    test_db.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Pulse 1",
                pulse_created=datetime(2024, 1, 1),
                is_aggregator=True,
                source="alpha",
                source_url="https://alpha.example/1",
                fetched_at=datetime(2024, 1, 2),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-1",
                pulse_name="Pulse 1",
                pulse_created=datetime(2024, 1, 1),
                is_aggregator=False,
                source="alpha",
                source_url="https://alpha.example/2",
                fetched_at=datetime(2024, 1, 2),
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="198.51.100.1",
                pulse_id="pulse-2",
                pulse_name="Pulse 2",
                pulse_created=datetime(2024, 2, 1),
                is_aggregator=False,
                source="beta",
                source_url="https://beta.example/1",
                fetched_at=datetime(2024, 2, 2),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.net",
                pulse_id="pulse-2",
                pulse_name="Pulse 2",
                pulse_created=datetime(2024, 2, 1),
                is_aggregator=False,
                source="beta",
                source_url="https://beta.example/2",
                fetched_at=datetime(2024, 2, 2),
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="203.0.113.1",
                pulse_id="pulse-2",
                pulse_name="Pulse 2",
                pulse_created=datetime(2024, 2, 1),
                is_aggregator=False,
                source="beta",
                source_url="https://beta.example/3",
                fetched_at=datetime(2024, 2, 2),
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/threat-intel/sources")
    def threat_intel_sources(db: Session = Depends(get_session)):
        return threat_intel_source_distribution(db)

    response = TestClient(that_app).get("/api/threat-intel/sources")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 5
    assert len(payload["by_source"]) == 2
    assert payload["aggregators"] == 1
    assert payload["direct"] == 4
    assert payload["distinct_pulses"] == 2
    assert len(payload["by_indicator_type"]) == 2
    assert payload["oldest_pulse"] is not None
    assert payload["newest_pulse"] is not None

    test_db.close()
    test_engine.dispose()
    print("PASS")