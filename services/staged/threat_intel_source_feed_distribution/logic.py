"""logic.py -- the service's data/computation layer (one concern, one file).

Computes the distribution of threat-intelligence indicators across source
feeds and indicator types using the real application data layer.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _iso8601(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _text(value: Any, fallback: str = "unknown") -> str:
    if value is None:
        return fallback
    return str(value)


def source_feed_distribution(db: Session) -> Dict[str, Any]:
    """Return grouped source/indicator counts and aggregate totals."""
    group_rows = db.execute(
        select(
            ThreatIntelRef.source,
            ThreatIntelRef.indicator_type,
            func.count(ThreatIntelRef.id).label("count"),
            func.min(ThreatIntelRef.fetched_at).label("oldest_fetched_at"),
            func.max(ThreatIntelRef.fetched_at).label("newest_fetched_at"),
            func.max(
                case(
                    (ThreatIntelRef.is_aggregator.is_(True), 1),
                    else_=0,
                )
            ).label("is_aggregator"),
        )
        .group_by(
            ThreatIntelRef.source,
            ThreatIntelRef.indicator_type,
        )
        .order_by(
            ThreatIntelRef.source,
            ThreatIntelRef.indicator_type,
        )
    ).all()

    totals_row = db.execute(
        select(
            func.count(ThreatIntelRef.id),
            func.count(distinct(ThreatIntelRef.source)),
            func.count(distinct(ThreatIntelRef.indicator_type)),
            func.coalesce(
                func.sum(
                    case(
                        (ThreatIntelRef.is_aggregator.is_(True), 1),
                        else_=0,
                    )
                ),
                0,
            ),
        )
    ).one()

    total_rows = int(totals_row[0] or 0)
    distinct_sources = int(totals_row[1] or 0)
    distinct_indicator_types = int(totals_row[2] or 0)
    aggregator_rows = int(totals_row[3] or 0)
    aggregator_row_share = (
        float(aggregator_rows / total_rows) if total_rows else 0.0
    )

    sources: List[Dict[str, Any]] = []
    for source, indicator_type, count, oldest, newest, is_aggregator in group_rows:
        sources.append(
            {
                "source": _text(source),
                "indicator_type": _text(indicator_type),
                "count": int(count or 0),
                "is_aggregator": bool(is_aggregator),
                "oldest_fetched_at": _iso8601(oldest),
                "newest_fetched_at": _iso8601(newest),
            }
        )

    totals = {
        "total_rows": total_rows,
        "distinct_sources": distinct_sources,
        "distinct_indicator_types": distinct_indicator_types,
        "aggregator_row_share": aggregator_row_share,
    }

    return {
        "total": total_rows,
        "sources": sources,
        "aggregator_row_share": aggregator_row_share,
        "totals": totals,
    }


def distribution_payload(db: Session) -> Dict[str, Any]:
    """Return the public route payload."""
    result = source_feed_distribution(db)
    return {
        "total": int(result["total"]),
        "sources": result["sources"],
        "aggregator_row_share": float(result["aggregator_row_share"]),
    }


get_source_feed_distribution = distribution_payload


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    with TestingSession() as session:
        session.add_all(
            [
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    source="otx",
                    is_aggregator=False,
                    pulse_id=1,
                    source_url="https://otx.example/1",
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    source="otx",
                    is_aggregator=False,
                    pulse_id=1,
                    source_url="https://otx.example/2",
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="198.51.100.1",
                    source="circl",
                    is_aggregator=False,
                    pulse_id=2,
                    source_url="https://circl.example/1",
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="example.test",
                    source="misp",
                    is_aggregator=True,
                    pulse_id=3,
                    source_url="https://misp.example/1",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/threat-intel/source-feed-distribution")
    def source_feed_distribution_route(db: Session = Depends(get_session)):
        return distribution_payload(db)

    that_app.dependency_overrides[get_session] = override_get_session
    client = TestClient(that_app)
    response = client.get("/api/threat-intel/source-feed-distribution")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 4, payload
    assert any(
        group["source"] == "otx" and group["count"] == 2
        for group in payload["sources"]
    ), payload
    assert payload["aggregator_row_share"] == 0.25, payload
    print("PASS")