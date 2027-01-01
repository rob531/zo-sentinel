"""Router for threat-intelligence aggregator-share reporting."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import get_aggregator_share

router = APIRouter(
    prefix="/api/threat-intel",
    tags=["threat-intel"],
)


class SourceAggregatorShare(BaseModel):
    source: str
    indicators: int
    distinct_values: int
    distinct_pulses: int
    aggregator_indicators: int
    aggregator_share: float
    newest_fetched_at: str | None


class AggregatorShareResponse(BaseModel):
    days: int
    total_indicators: int
    aggregator_indicators: int
    aggregator_share: float
    distinct_pulses: int
    by_source: list[SourceAggregatorShare]
    generated_at: str


def _stringify_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


@router.get("/aggregator-share", response_model=AggregatorShareResponse)
def aggregator_share(
    days: int = Query(30, ge=1),
    db: Session = Depends(get_session),
) -> AggregatorShareResponse:
    result = get_aggregator_share(db, days)
    payload = dict(result)
    payload["days"] = days
    payload.setdefault("generated_at", datetime.now(timezone.utc).isoformat())
    payload["by_source"] = [
        {
            **dict(source),
            "newest_fetched_at": _stringify_timestamp(
                dict(source).get("newest_fetched_at")
            ),
        }
        for source in payload.get("by_source", [])
    ]
    return AggregatorShareResponse(**payload)


if __name__ == "__main__":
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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    rows = [
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value=f"192.0.2.{index}",
            pulse_id=f"pulse-{index % 2}",
            pulse_name=f"Pulse {index % 2}",
            source=f"source-{index % 2}",
            source_url=f"https://example.test/{index}",
            fetched_at=now,
            is_aggregator=index < 4,
        )
        for index in range(6)
    ]

    with TestSession() as session:
        session.add_all(rows)
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/threat-intel/aggregator-share")
        assert response.status_code == 200
        body = response.json()
        assert body["total_indicators"] == 6
        assert body["aggregator_indicators"] == 4
        assert abs(body["aggregator_share"] - (4 / 6)) <= 1e-6
        assert len(body["by_source"]) == 2

    print("PASS")