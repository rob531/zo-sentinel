"""logic.py -- the service's data/computation layer.

Computes threat-intelligence indicator activity from the real application
 database models. The router remains responsible for HTTP and response models.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def _limit_value(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit must be an integer") from exc
    return min(max(value, 1), MAX_LIMIT)


def get_top_indicator_types(db: Session, limit: int = DEFAULT_LIMIT) -> Dict[str, Any]:
    """Return the most active indicator types and their top values."""
    limit = _limit_value(limit)

    grouped = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            func.count(func.distinct(ThreatIntelRef.indicator_value)),
            func.count(func.distinct(ThreatIntelRef.pulse_id)),
            func.count(
                func.distinct(
                    case(
                        (ThreatIntelRef.is_aggregator.is_(True), ThreatIntelRef.indicator_value),
                        else_=None,
                    )
                )
            ),
        )
        .group_by(ThreatIntelRef.indicator_type)
        .order_by(
            func.count(func.distinct(ThreatIntelRef.indicator_value)).desc(),
            ThreatIntelRef.indicator_type.asc(),
        )
    ).all()

    total_types = len(grouped)
    total_indicators = sum(int(row[1]) for row in grouped)

    types: List[Dict[str, Any]] = []
    for indicator_type, indicators, pulses, aggregator_indicators in grouped[:limit]:
        value_rows = db.execute(
            select(
                ThreatIntelRef.indicator_value,
                func.count(),
            )
            .where(ThreatIntelRef.indicator_type == indicator_type)
            .group_by(ThreatIntelRef.indicator_value)
            .order_by(func.count().desc(), ThreatIntelRef.indicator_value.asc())
            .limit(10)
        ).all()

        types.append(
            {
                "indicator_type": str(indicator_type),
                "indicators": int(indicators),
                "pulses": int(pulses),
                "aggregator_indicators": int(aggregator_indicators),
                "top_values": [
                    {"value": str(value), "count": int(count)}
                    for value, count in value_rows
                ],
            }
        )

    return {
        "total_types": total_types,
        "total_indicators": total_indicators,
        "types": types,
    }


def top_indicator_types(
    db: Session, limit: int = DEFAULT_LIMIT
) -> Dict[str, Any]:
    """Compatibility name for the indicator-type aggregation."""
    return get_top_indicator_types(db, limit)


def top_indicators(
    db: Session, limit: int = DEFAULT_LIMIT
) -> Dict[str, Any]:
    """Compatibility name for the indicator aggregation."""
    return get_top_indicator_types(db, limit)


def get_top_indicators(
    db: Session, limit: int = DEFAULT_LIMIT
) -> Dict[str, Any]:
    """Compatibility name for the indicator aggregation."""
    return get_top_indicator_types(db, limit)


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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/threat-intel/indicators/top")
    def indicator_top(
        limit: int = DEFAULT_LIMIT,
        db: Session = Depends(get_session),
    ):
        return get_top_indicator_types(db, limit)

    with TestSession() as session:
        rows = [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="198.51.100.10",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                is_aggregator=False,
                source="fixture",
                source_url="https://example.invalid/1",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="198.51.100.11",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                is_aggregator=False,
                source="fixture",
                source_url="https://example.invalid/2",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="198.51.100.12",
                pulse_id="pulse-2",
                pulse_name="Pulse Two",
                is_aggregator=True,
                source="fixture",
                source_url="https://example.invalid/3",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.invalid",
                pulse_id="pulse-2",
                pulse_name="Pulse Two",
                is_aggregator=False,
                source="fixture",
                source_url="https://example.invalid/4",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="sample.invalid",
                pulse_id="pulse-3",
                pulse_name="Pulse Three",
                is_aggregator=False,
                source="fixture",
                source_url="https://example.invalid/5",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="test.invalid",
                pulse_id="pulse-3",
                pulse_name="Pulse Three",
                is_aggregator=True,
                source="fixture",
                source_url="https://example.invalid/6",
            ),
        ]
        session.add_all(rows)
        session.commit()

    response = TestClient(test_app).get("/api/threat-intel/indicators/top?limit=20")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_types"] == 2, body
    assert body["total_indicators"] == 6, body
    ip_type = next(item for item in body["types"] if item["indicator_type"] == "ip")
    assert ip_type["indicators"] == 3, body
    assert ip_type["top_values"], body
    print("PASS")