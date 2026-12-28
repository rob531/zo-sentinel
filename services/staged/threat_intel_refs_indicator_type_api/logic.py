"""logic.py -- threat intelligence indicator-type aggregation over the real data layer."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _as_utc(value: datetime) -> datetime:
    """Treat naive database timestamps as UTC for consistent age calculations."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_indicator_type_rollup(db: Session) -> List[Dict[str, object]]:
    """Return per-indicator-type counts and freshness from threat_intel_refs."""
    aggregator_count = case(
        (ThreatIntelRef.is_aggregator.is_(True), 1),
        else_=0,
    )

    rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            func.count(func.distinct(ThreatIntelRef.indicator_value)),
            func.count(func.distinct(ThreatIntelRef.source)),
            func.sum(aggregator_count),
            func.max(ThreatIntelRef.fetched_at),
        )
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(
            func.count(func.distinct(ThreatIntelRef.indicator_value)).desc(),
            ThreatIntelRef.indicator_type.asc(),
        )
    ).all()

    now = datetime.now(timezone.utc)
    result: List[Dict[str, object]] = []
    for indicator_type, distinct_indicators, distinct_sources, aggregator_refs, newest_fetched_at in rows:
        newest: Optional[datetime] = newest_fetched_at
        newest_value: Optional[str] = None
        age_days: Optional[float] = None
        if newest is not None:
            newest_value = newest.isoformat()
            age_days = max(
                0.0,
                (now - _as_utc(newest)).total_seconds() / 86400.0,
            )

        result.append(
            {
                "indicator_type": str(indicator_type),
                "distinct_indicators": int(distinct_indicators or 0),
                "distinct_sources": int(distinct_sources or 0),
                "aggregator_refs": int(aggregator_refs or 0),
                "newest_fetched_at": newest_value,
                "age_days": age_days,
            }
        )

    return result


def count_indicator_type_refs(db: Session) -> int:
    """Return the total number of threat intelligence references."""
    return int(db.execute(select(func.count()).select_from(ThreatIntelRef)).scalar_one())


# Compatibility aliases for callers using the service's shorter naming variants.
indicator_type_rollup = get_indicator_type_rollup
build_indicator_type_rollup = get_indicator_type_rollup


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from starlette.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    ThreatIntelRef.__table__.create(bind=engine)

    session = TestingSession()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Test pulse",
                pulse_created=now,
                is_aggregator=False,
                source="source-a",
                source_url="https://example.test/a",
                fetched_at=now - timedelta(days=2),
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-2",
                pulse_name="Test pulse 2",
                pulse_created=now,
                is_aggregator=False,
                source="source-b",
                source_url="https://example.test/b",
                fetched_at=now - timedelta(days=1),
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="198.51.100.1",
                pulse_id="pulse-3",
                pulse_name="Test pulse 3",
                pulse_created=now,
                is_aggregator=True,
                source="source-c",
                source_url="https://example.test/c",
                fetched_at=now,
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-4",
                pulse_name="Test pulse 4",
                pulse_created=now,
                is_aggregator=False,
                source="source-a",
                source_url="https://example.test/d",
                fetched_at=now - timedelta(days=3),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-5",
                pulse_name="Test pulse 5",
                pulse_created=now,
                is_aggregator=False,
                source="source-a",
                source_url="https://example.test/e",
                fetched_at=now - timedelta(days=4),
            ),
        ]
    )
    session.commit()

    def override_get_session():
        with TestingSession() as test_session:
            yield test_session

    that_app = FastAPI()

    @that_app.get("/api/threat-intel/indicator-types")
    def indicator_types(session: Session = __import__("fastapi").Depends(get_session)):
        return {
            "total_refs": count_indicator_type_refs(session),
            "by_indicator_type": get_indicator_type_rollup(session),
        }

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/threat-intel/indicator-types")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["by_indicator_type"]) == 2
    assert payload["by_indicator_type"][0]["indicator_type"] == "ip"
    assert payload["by_indicator_type"][0]["distinct_indicators"] == 2
    print("PASS")