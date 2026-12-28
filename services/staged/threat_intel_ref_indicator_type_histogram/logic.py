"""Data and computation layer for threat-intel reference indicator analytics."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


class IndicatorTypeCount(BaseModel):
    indicator_type: str
    count: int


class SourceBreakdown(BaseModel):
    source: str
    refs: int
    pulse_span_hours: float


class ThreatIntelRefIndicatorTypeHistogramResponse(BaseModel):
    total_refs: int
    distinct_pulses: int
    aggregator_ratio: float
    by_indicator_type: List[IndicatorTypeCount]
    by_source: List[SourceBreakdown]
    null_indicator_type: int


def session_dependency(db: Session = Depends(get_session)) -> Session:
    """Provide the application's real database session to API dependencies."""
    return db


def build_threat_intel_ref_indicator_type_histogram(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Build indicator, source, pulse, aggregator, and freshness statistics."""
    statement = select(
        ThreatIntelRef.indicator_type,
        ThreatIntelRef.source,
        ThreatIntelRef.pulse_id,
        ThreatIntelRef.is_aggregator,
        ThreatIntelRef.fetched_at,
    )
    if source is not None:
        statement = statement.where(ThreatIntelRef.source == source)

    rows = db.execute(statement).all()

    indicator_counts: Dict[str, int] = {}
    source_counts: Dict[str, int] = {}
    source_times: Dict[str, List[datetime]] = {}
    pulse_ids = set()
    aggregator_count = 0
    null_indicator_type = 0

    for indicator_type, row_source, pulse_id, is_aggregator, fetched_at in rows:
        if indicator_type is None:
            null_indicator_type += 1
        else:
            indicator_counts[indicator_type] = indicator_counts.get(indicator_type, 0) + 1

        source_name = row_source if row_source is not None else "unknown"
        source_counts[source_name] = source_counts.get(source_name, 0) + 1
        if pulse_id is not None:
            pulse_ids.add(pulse_id)
        if bool(is_aggregator):
            aggregator_count += 1
        if fetched_at is not None:
            source_times.setdefault(source_name, []).append(fetched_at)

    by_source = []
    for source_name in sorted(source_counts):
        times = source_times.get(source_name, [])
        if len(times) >= 2:
            pulse_span_hours = (max(times) - min(times)).total_seconds() / 3600.0
        else:
            pulse_span_hours = 0.0
        by_source.append(
            {
                "source": source_name,
                "refs": source_counts[source_name],
                "pulse_span_hours": pulse_span_hours,
            }
        )

    total_refs = len(rows)
    aggregator_ratio = aggregator_count / total_refs if total_refs else 0.0

    return {
        "total_refs": total_refs,
        "distinct_pulses": len(pulse_ids),
        "aggregator_ratio": aggregator_ratio,
        "by_indicator_type": [
            {"indicator_type": indicator_type, "count": indicator_counts[indicator_type]}
            for indicator_type in sorted(indicator_counts)
        ],
        "by_source": by_source,
        "null_indicator_type": null_indicator_type,
    }


def get_threat_intel_ref_indicator_type_histogram(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    return build_threat_intel_ref_indicator_type_histogram(db, source=source)


def indicator_type_histogram(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    return build_threat_intel_ref_indicator_type_histogram(db, source=source)


if __name__ == "__main__":
    from datetime import timezone

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-1",
                    pulse_name="Pulse One",
                    pulse_created=datetime.now(timezone.utc),
                    is_aggregator=True,
                    source="alpha",
                    source_url="https://alpha.example/1",
                    fetched_at=datetime.now(timezone.utc),
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    pulse_id="pulse-1",
                    pulse_name="Pulse One",
                    is_aggregator=False,
                    source="alpha",
                    source_url="https://alpha.example/2",
                    fetched_at=datetime.now(timezone.utc),
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.com",
                    pulse_id="pulse-2",
                    pulse_name="Pulse Two",
                    is_aggregator=False,
                    source="beta",
                    source_url="https://beta.example/1",
                    fetched_at=datetime.now(timezone.utc),
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.org",
                    pulse_id="pulse-3",
                    pulse_name="Pulse Three",
                    is_aggregator=False,
                    source="beta",
                    source_url="https://beta.example/2",
                    fetched_at=datetime.now(timezone.utc),
                ),
                ThreatIntelRef(
                    indicator_type="url",
                    indicator_value="https://example.net/path",
                    pulse_id="pulse-4",
                    pulse_name="Pulse Four",
                    is_aggregator=False,
                    source="alpha",
                    source_url="https://alpha.example/3",
                    fetched_at=datetime.now(timezone.utc),
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/threat-intel/indicator-types")
    def indicator_types(db: Session = Depends(get_session)) -> Dict[str, object]:
        return build_threat_intel_ref_indicator_type_histogram(db)

    def override_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_session

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/threat-intel/indicator-types")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_refs"] == 5
    assert sum(item["count"] for item in payload["by_indicator_type"]) == 5
    assert 0 < payload["aggregator_ratio"] < 1
    print("PASS")