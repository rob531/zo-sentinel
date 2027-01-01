"""HTTP surface for threat-intelligence source diversity metrics."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterator

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import source_diversity

router = APIRouter(prefix="/api", tags=["threat-intel"])


class SourceBreakdown(BaseModel):
    source: str
    count: int
    distinct_indicators: int


class IndicatorTypeBreakdown(BaseModel):
    indicator_type: str
    count: int


class AggregatorBreakdown(BaseModel):
    is_aggregator: bool
    count: int


class SourceDiversityResponse(BaseModel):
    total_refs: int
    distinct_sources: int
    distinct_pulses: int
    distinct_indicators: int
    by_source: list[SourceBreakdown]
    by_indicator_type: list[IndicatorTypeBreakdown]
    by_aggregator_flag: list[AggregatorBreakdown]
    median_fetch_lag_seconds: float


@router.get(
    "/threat-intel/source-diversity",
    response_model=SourceDiversityResponse,
)
def get_source_diversity(
    db: Session = Depends(get_session),
) -> SourceDiversityResponse:
    metrics = source_diversity(db)
    if isinstance(metrics, dict):
        return SourceDiversityResponse(**metrics)
    return SourceDiversityResponse.model_validate(metrics, from_attributes=True)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    now = datetime.utcnow()
    rows = [
        ThreatIntelRef(
            id=1,
            indicator_type="ipv4",
            indicator_value="192.0.2.1",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            pulse_created=now - timedelta(days=2),
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/feed",
            fetched_at=now - timedelta(seconds=60),
        ),
        ThreatIntelRef(
            id=2,
            indicator_type="ipv4",
            indicator_value="192.0.2.2",
            pulse_id="pulse-a",
            pulse_name="Pulse A",
            pulse_created=now - timedelta(days=2),
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/feed",
            fetched_at=now - timedelta(seconds=120),
        ),
        ThreatIntelRef(
            id=3,
            indicator_type="domain",
            indicator_value="example.test",
            pulse_id="pulse-b",
            pulse_name="Pulse B",
            pulse_created=now - timedelta(days=1),
            is_aggregator=True,
            source="beta",
            source_url="https://beta.example/feed",
            fetched_at=now - timedelta(seconds=180),
        ),
        ThreatIntelRef(
            id=4,
            indicator_type="domain",
            indicator_value="other.test",
            pulse_id="pulse-b",
            pulse_name="Pulse B",
            pulse_created=now - timedelta(days=1),
            is_aggregator=True,
            source="beta",
            source_url="https://beta.example/feed",
            fetched_at=now - timedelta(seconds=240),
        ),
    ]

    with session_factory() as session:
        session.add_all(rows)
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/threat-intel/source-diversity")
    response.raise_for_status()
    payload = response.json()

    assert payload["total_refs"] == 4
    assert payload["distinct_sources"] == 2
    assert len(payload["by_indicator_type"]) == 2
    assert sum(item["count"] for item in payload["by_aggregator_flag"]) == 4
    print("PASS")


if __name__ == "__main__":
    _self_test()