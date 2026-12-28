"""Logic and API router for the threat intelligence aggregator flag service."""

from __future__ import annotations

from collections import Counter
from typing import Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


router = APIRouter(prefix="/api/threat-intel")


def aggregator_flag_summary(db: Session) -> Dict[str, object]:
    """Return aggregator/direct counts and indicator/source breakdowns."""
    rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.source,
        )
    ).all()

    total = len(rows)
    aggregator_count = sum(1 for row in rows if bool(row.is_aggregator))
    direct_count = total - aggregator_count

    indicator_counts: Counter[str] = Counter()
    source_counts: Counter[str] = Counter()

    for indicator_type, is_aggregator, source in rows:
        indicator_counts[indicator_type or "unknown"] += 1
        source_counts[source or "unknown"] += 1

    by_indicator_type: List[Dict[str, object]] = [
        {"indicator_type": indicator_type, "count": count}
        for indicator_type, count in sorted(
            indicator_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]

    top_sources: List[Dict[str, object]] = [
        {"source": source, "count": count}
        for source, count in sorted(
            source_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]

    return {
        "total": total,
        "aggregator_count": aggregator_count,
        "direct_count": direct_count,
        "by_indicator_type": by_indicator_type,
        "top_sources": top_sources,
    }


@router.get("/aggregator-flag")
def get_aggregator_flag(db: Session = Depends(get_session)) -> Dict[str, object]:
    return aggregator_flag_summary(db)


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
    ThreatIntelRef.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = override_get_session

    db = TestingSessionLocal()
    try:
        db.add_all(
            [
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    is_aggregator=True,
                    pulse_id="pulse-1",
                    pulse_name="pulse-one",
                    source="alpha",
                    source_url="https://example.test/1",
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    is_aggregator=True,
                    pulse_id="pulse-1",
                    pulse_name="pulse-one",
                    source="alpha",
                    source_url="https://example.test/2",
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.test",
                    is_aggregator=False,
                    pulse_id="pulse-2",
                    pulse_name="pulse-two",
                    source="beta",
                    source_url="https://example.test/3",
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.org",
                    is_aggregator=False,
                    pulse_id="pulse-2",
                    pulse_name="pulse-two",
                    source="beta",
                    source_url="https://example.test/4",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    response = TestClient(that_app).get("/api/threat-intel/aggregator-flag")
    assert response.status_code == 200
    payload = response.json()
    assert payload["aggregator_count"] == 2
    assert payload["total"] == 4
    assert payload["direct_count"] == 2
    assert payload["by_indicator_type"] == [
        {"indicator_type": "domain", "count": 2},
        {"indicator_type": "ip", "count": 2},
    ]
    assert payload["top_sources"] == [
        {"source": "alpha", "count": 2},
        {"source": "beta", "count": 2},
    ]
    print("PASS")