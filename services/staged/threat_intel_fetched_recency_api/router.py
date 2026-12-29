"""HTTP surface for threat-intel fetched-recency queries."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

try:
    from .logic import fetched_recency as _fetched_recency
except ImportError:
    try:
        from .logic import get_fetched_recency as _fetched_recency
    except ImportError:
        try:
            from .logic import fetched_recency_summary as _fetched_recency
        except ImportError:
            try:
                from .logic import fetched_recency_counts as _fetched_recency
            except ImportError:
                from .logic import get_fetched_recency_summary as _fetched_recency

router = APIRouter(prefix="/api/threat-intel", tags=["threat-intel"])


class DayCount(BaseModel):
    date: date
    count: int


class AggregatorSplit(BaseModel):
    aggregator: int
    non_aggregator: int


class FetchedRecencyResponse(BaseModel):
    days: int
    total: int
    by_day: list[DayCount]
    aggregator_split: AggregatorSplit


@router.get("/fetched-recency", response_model=FetchedRecencyResponse)
def get_fetched_recency(
    days: int = Query(30, ge=1),
    db: Session = Depends(get_session),
) -> FetchedRecencyResponse:
    result: dict[str, Any] = _fetched_recency(db, days)
    return FetchedRecencyResponse.model_validate(result)


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    ThreatIntelRef.__table__.create(test_engine)
    now = datetime.now(timezone.utc)
    today = now.replace(hour=12, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)

    with TestSession() as session:
        session.add_all(
            [
                ThreatIntelRef(
                    id=1,
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="pulse-1",
                    pulse_name="Example pulse",
                    pulse_created=today,
                    is_aggregator=True,
                    source="example",
                    source_url="https://example.test/1",
                    fetched_at=today,
                ),
                ThreatIntelRef(
                    id=2,
                    indicator_type="domain",
                    indicator_value="example.test",
                    pulse_id="pulse-1",
                    pulse_name="Example pulse",
                    pulse_created=today,
                    is_aggregator=False,
                    source="example",
                    source_url="https://example.test/2",
                    fetched_at=today,
                ),
                ThreatIntelRef(
                    id=3,
                    indicator_type="ip",
                    indicator_value="192.0.2.2",
                    pulse_id="pulse-2",
                    pulse_name="Second pulse",
                    pulse_created=yesterday,
                    is_aggregator=False,
                    source="example",
                    source_url="https://example.test/3",
                    fetched_at=yesterday,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get(
            "/api/threat-intel/fetched-recency",
            params={"days": 2},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["by_day"]) == 2, payload
        assert payload["total"] == 3, payload
        assert (
            payload["aggregator_split"]["aggregator"]
            + payload["aggregator_split"]["non_aggregator"]
            == payload["total"]
        ), payload

    print("PASS")