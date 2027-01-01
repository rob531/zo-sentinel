"""HTTP surface for threat reference aggregator coverage."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import aggregate_refs

router = APIRouter(prefix="/api", tags=["threat-intel"])


class IndicatorTypeCoverage(BaseModel):
    indicator_type: str
    total: int
    aggregator: int
    direct: int
    distinct_sources: int
    distinct_pulses: int
    latest_fetched_at: datetime | None
    earliest_fetched_at: datetime | None


class CoverageTotals(BaseModel):
    indicators: int
    aggregator: int
    direct: int
    distinct_sources: int


class AggregatorCoverageResponse(BaseModel):
    indicator_types: list[IndicatorTypeCoverage]
    totals: CoverageTotals
    generated_at: datetime


@router.get(
    "/threat-intel/aggregator-coverage",
    response_model=AggregatorCoverageResponse,
)
def get_aggregator_coverage(
    db: Session = Depends(get_session),
) -> AggregatorCoverageResponse:
    rows = db.execute(select(ThreatIntelRef)).scalars().all()
    return AggregatorCoverageResponse(**aggregate_refs(rows))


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
    ThreatIntelRef.__table__.create(engine)
    test_session = sessionmaker(bind=engine)()

    test_session.add_all(
        [
            ThreatIntelRef(
                id=1,
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Pulse 1",
                pulse_created=datetime.now(timezone.utc),
                is_aggregator=True,
                source="aggregator-a",
                source_url="https://example.test/a",
                fetched_at=datetime.now(timezone.utc),
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-2",
                pulse_name="Pulse 2",
                pulse_created=datetime.now(timezone.utc),
                is_aggregator=True,
                source="aggregator-b",
                source_url="https://example.test/b",
                fetched_at=datetime.now(timezone.utc),
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-1",
                pulse_name="Pulse 1",
                pulse_created=datetime.now(timezone.utc),
                is_aggregator=False,
                source="direct-a",
                source_url="https://example.test/c",
                fetched_at=datetime.now(timezone.utc),
            ),
            ThreatIntelRef(
                id=4,
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-2",
                pulse_name="Pulse 2",
                pulse_created=datetime.now(timezone.utc),
                is_aggregator=False,
                source="direct-b",
                source_url="https://example.test/d",
                fetched_at=datetime.now(timezone.utc),
            ),
        ]
    )
    test_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_session

    response = TestClient(test_app).get("/api/threat-intel/aggregator-coverage")
    payload = response.json()
    assert response.status_code == 200
    assert payload["totals"]["indicators"] == 4
    assert payload["totals"]["aggregator"] == 2
    assert any(item["direct"] == 2 for item in payload["indicator_types"])
    print("PASS")
    test_session.close()
    engine.dispose()