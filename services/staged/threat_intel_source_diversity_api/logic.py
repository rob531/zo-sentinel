"""logic.py -- the service's data/computation layer (one concern, one file).

The service exposes read-only diversity and freshness metrics for threat
intelligence references stored in the application database.
"""
from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def get_source_diversity(db: Session) -> Dict[str, Any]:
    """Compute diversity and freshness metrics for threat-intelligence refs."""
    total_refs = int(
        db.execute(select(func.count()).select_from(ThreatIntelRef)).scalar_one()
    )
    distinct_sources = int(
        db.execute(
            select(func.count(func.distinct(ThreatIntelRef.source)))
        ).scalar_one()
    )
    distinct_pulses = int(
        db.execute(
            select(func.count(func.distinct(ThreatIntelRef.pulse_id)))
        ).scalar_one()
    )
    distinct_indicators = int(
        db.execute(
            select(func.count(func.distinct(ThreatIntelRef.indicator_value)))
        ).scalar_one()
    )

    source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(),
            func.count(func.distinct(ThreatIntelRef.indicator_value)),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()
    by_source: List[Dict[str, Any]] = [
        {
            "source": source or "unknown",
            "count": int(count),
            "distinct_indicators": int(distinct_indicator_count),
        }
        for source, count, distinct_indicator_count in source_rows
    ]

    indicator_type_rows = db.execute(
        select(ThreatIntelRef.indicator_type, func.count())
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(ThreatIntelRef.indicator_type)
    ).all()
    by_indicator_type: List[Dict[str, Any]] = [
        {"indicator_type": indicator_type or "unknown", "count": int(count)}
        for indicator_type, count in indicator_type_rows
    ]

    aggregator_rows = db.execute(
        select(ThreatIntelRef.is_aggregator, func.count())
        .group_by(ThreatIntelRef.is_aggregator)
        .order_by(ThreatIntelRef.is_aggregator)
    ).all()
    by_aggregator_flag: List[Dict[str, Any]] = [
        {"is_aggregator": bool(is_aggregator), "count": int(count)}
        for is_aggregator, count in aggregator_rows
    ]

    fetched_times = db.execute(
        select(ThreatIntelRef.fetched_at)
        .order_by(ThreatIntelRef.fetched_at)
    ).scalars().all()
    usable_times = [value for value in fetched_times if value is not None]
    if usable_times:
        newest = max(usable_times)
        lags = [(newest - value).total_seconds() for value in usable_times]
        median_fetch_lag_seconds = float(median(lags))
    else:
        median_fetch_lag_seconds = 0.0

    return {
        "total_refs": total_refs,
        "distinct_sources": distinct_sources,
        "distinct_pulses": distinct_pulses,
        "distinct_indicators": distinct_indicators,
        "by_source": by_source,
        "by_indicator_type": by_indicator_type,
        "by_aggregator_flag": by_aggregator_flag,
        "median_fetch_lag_seconds": median_fetch_lag_seconds,
    }


source_diversity = get_source_diversity
compute_source_diversity = get_source_diversity
get_source_diversity_metrics = get_source_diversity


if __name__ == "__main__":
    from datetime import timedelta, timezone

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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    test_session = TestSession()
    test_session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Pulse 1",
                source="source-a",
                source_url="https://source-a.example/1",
                is_aggregator=False,
                fetched_at=now - timedelta(seconds=10),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example-a.test",
                pulse_id="pulse-1",
                pulse_name="Pulse 1",
                source="source-a",
                source_url="https://source-a.example/2",
                is_aggregator=True,
                fetched_at=now - timedelta(seconds=20),
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-2",
                pulse_name="Pulse 2",
                source="source-b",
                source_url="https://source-b.example/1",
                is_aggregator=False,
                fetched_at=now - timedelta(seconds=30),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example-b.test",
                pulse_id="pulse-2",
                pulse_name="Pulse 2",
                source="source-b",
                source_url="https://source-b.example/2",
                is_aggregator=False,
                fetched_at=now - timedelta(seconds=40),
            ),
        ]
    )
    test_session.commit()

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/threat-intel/source-diversity")
    def source_diversity_endpoint(session: Session = Depends(get_session)):
        return get_source_diversity(session)

    response = TestClient(that_app).get("/api/threat-intel/source-diversity")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_refs"] == 4
    assert payload["distinct_sources"] == 2
    assert len(payload["by_indicator_type"]) == 2
    assert sum(item["count"] for item in payload["by_aggregator_flag"]) == 4
    print("PASS")
    test_session.close()
    test_engine.dispose()