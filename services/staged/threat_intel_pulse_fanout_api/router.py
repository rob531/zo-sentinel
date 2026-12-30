"""HTTP surface for threat-intel pulse fan-out reporting."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterator

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import compute_pulse_fanout

router = APIRouter(prefix="/api/threat-intel", tags=["threat-intel"])


class PulseFanoutItem(BaseModel):
    pulse_id: str
    pulse_name: str
    indicators: int
    aggregator_indicators: int
    sources: int
    indicator_types: list[str]
    pulse_created: str


class PulseFanoutResponse(BaseModel):
    pulses: list[PulseFanoutItem]
    total_indicators: int
    distinct_pulses: int
    aggregator_share: float


@router.get("/pulse-fanout", response_model=PulseFanoutResponse)
def get_pulse_fanout(
    limit: int = Query(default=50, ge=1),
    indicator_type: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> PulseFanoutResponse:
    statement = select(
        ThreatIntelRef.id,
        ThreatIntelRef.indicator_type,
        ThreatIntelRef.indicator_value,
        ThreatIntelRef.pulse_id,
        ThreatIntelRef.pulse_name,
        ThreatIntelRef.pulse_created,
        ThreatIntelRef.is_aggregator,
        ThreatIntelRef.source,
        ThreatIntelRef.source_url,
        ThreatIntelRef.fetched_at,
    )
    if indicator_type is not None:
        statement = statement.where(ThreatIntelRef.indicator_type == indicator_type)

    rows = [dict(row) for row in db.execute(statement).mappings().all()]
    return PulseFanoutResponse(**compute_pulse_fanout(rows, limit=limit))


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    test_session_factory = sessionmaker(
        bind=test_engine,
        class_=Session,
        expire_on_commit=False,
    )

    with test_session_factory() as test_session:
        test_session.add_all(
            [
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="one.example",
                    pulse_id="P1",
                    pulse_name="P1",
                    pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    is_aggregator=False,
                    source="source-a",
                    source_url="https://source-a.example/one",
                ),
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value="192.0.2.1",
                    pulse_id="P1",
                    pulse_name="P1",
                    pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    is_aggregator=True,
                    source="source-b",
                    source_url="https://source-b.example/two",
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="two.example",
                    pulse_id="P1",
                    pulse_name="P1",
                    pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    is_aggregator=False,
                    source="source-a",
                    source_url="https://source-a.example/three",
                ),
                ThreatIntelRef(
                    indicator_type="domain",
                    indicator_value="three.example",
                    pulse_id="P2",
                    pulse_name="P2",
                    pulse_created=datetime(2024, 1, 2, tzinfo=timezone.utc),
                    is_aggregator=False,
                    source="source-c",
                    source_url="https://source-c.example/four",
                ),
            ]
        )
        test_session.commit()

        def override_get_session() -> Iterator[Session]:
            yield test_session

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = override_get_session

        response = TestClient(test_app).get("/api/threat-intel/pulse-fanout")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_indicators"] == 4
        assert payload["distinct_pulses"] == 2
        pulse = next(item for item in payload["pulses"] if item["pulse_id"] == "P1")
        assert pulse["indicators"] == 3
        assert pulse["aggregator_indicators"] == 1

    print("PASS")