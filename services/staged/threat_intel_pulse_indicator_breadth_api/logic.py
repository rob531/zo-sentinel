"""Threat-intel pulse indicator breadth data and API layer."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import case, desc, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


class PulseBreadthEntry(BaseModel):
    pulse_id: Any
    pulse_name: Optional[str]
    indicator_types: int
    distinct_indicators: int
    rows: int
    has_aggregator: bool
    newest_pulse_created: Optional[datetime]
    newest_fetched_at: Optional[datetime]


class PulseBreadthResponse(BaseModel):
    limit: int
    pulses: list[PulseBreadthEntry]
    pulse_count: int
    totals: Dict[str, int]


def get_pulse_indicator_breadth(db: Session, limit: int = 25) -> Dict[str, Any]:
    """Return the pulses with the widest distinct indicator coverage."""
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")

    grouped = db.execute(
        select(
            ThreatIntelRef.pulse_id,
            func.max(ThreatIntelRef.pulse_name).label("pulse_name"),
            func.count(func.distinct(ThreatIntelRef.indicator_type)).label(
                "indicator_types"
            ),
            func.count(func.distinct(ThreatIntelRef.indicator_value)).label(
                "distinct_indicators"
            ),
            func.count().label("rows"),
            func.max(
                case(
                    (ThreatIntelRef.is_aggregator.is_(True), 1),
                    else_=0,
                )
            ).label("has_aggregator"),
            func.max(ThreatIntelRef.pulse_created).label("newest_pulse_created"),
            func.max(ThreatIntelRef.fetched_at).label("newest_fetched_at"),
        )
        .group_by(ThreatIntelRef.pulse_id)
        .order_by(
            desc("distinct_indicators"),
            desc("indicator_types"),
            ThreatIntelRef.pulse_id,
        )
        .limit(limit)
    ).all()

    pulses = [
        {
            "pulse_id": row.pulse_id,
            "pulse_name": row.pulse_name,
            "indicator_types": int(row.indicator_types),
            "distinct_indicators": int(row.distinct_indicators),
            "rows": int(row.rows),
            "has_aggregator": bool(row.has_aggregator),
            "newest_pulse_created": row.newest_pulse_created,
            "newest_fetched_at": row.newest_fetched_at,
        }
        for row in grouped
    ]

    total_rows, total_distinct_indicators = db.execute(
        select(
            func.count(),
            func.count(func.distinct(ThreatIntelRef.indicator_value)),
        )
    ).one()

    return {
        "limit": limit,
        "pulses": pulses,
        "pulse_count": len(pulses),
        "totals": {
            "rows": int(total_rows or 0),
            "distinct_indicators": int(total_distinct_indicators or 0),
        },
    }


router = APIRouter(prefix="/api")
api_router = router


@router.get(
    "/threat-intel/pulse-breadth",
    response_model=PulseBreadthResponse,
)
def read_pulse_breadth(
    limit: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return get_pulse_indicator_breadth(db, limit)


if __name__ == "__main__":
    from datetime import timezone

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                ThreatIntelRef(
                    id=1,
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="p1",
                    pulse_name="p1",
                    is_aggregator=True,
                    source="test",
                    source_url="https://example.test/p1",
                    fetched_at=datetime.now(timezone.utc),
                ),
                ThreatIntelRef(
                    id=2,
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="p1",
                    pulse_name="p1",
                    is_aggregator=False,
                    source="test",
                    source_url="https://example.test/p1",
                    fetched_at=datetime.now(timezone.utc),
                ),
                ThreatIntelRef(
                    id=3,
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    pulse_id="p2",
                    pulse_name="p2",
                    is_aggregator=False,
                    source="test",
                    source_url="https://example.test/p2",
                    fetched_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/threat-intel/pulse-breadth")
        assert response.status_code == 200
        payload = response.json()
        assert payload["pulse_count"] == 2
        p1 = next(item for item in payload["pulses"] if item["pulse_id"] == "p1")
        assert p1["distinct_indicators"] == 2
        assert p1["has_aggregator"] is True

    print("PASS")