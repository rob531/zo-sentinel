from __future__ import annotations

from collections.abc import Generator
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import get_indicator_mix

router = APIRouter(
    prefix="/api/threat-intel/aggregator-mix",
    tags=["threat-intel"],
)


class SourceCount(BaseModel):
    source: str
    count: int


class IndicatorTypeBreakdown(BaseModel):
    indicator_type: str
    total: int
    aggregator: int
    non_aggregator: int
    distinct_sources: int
    top_sources: list[SourceCount]


class IndicatorMixResponse(BaseModel):
    indicator_types: list[IndicatorTypeBreakdown]
    breakdown: list[IndicatorTypeBreakdown]


def _normalise_rows(result: Any) -> list[dict[str, Any]]:
    if isinstance(result, dict):
        rows = result.get("indicator_types")
        if rows is None:
            rows = result.get("breakdown", [])
        return list(rows)
    return list(result or [])


@router.get("", response_model=IndicatorMixResponse)
def get_aggregator_indicator_mix(
    db: Session = Depends(get_session),
) -> IndicatorMixResponse:
    rows = _normalise_rows(get_indicator_mix(db))
    breakdowns = [IndicatorTypeBreakdown.model_validate(row) for row in rows]
    return IndicatorMixResponse(
        indicator_types=breakdowns,
        breakdown=breakdowns,
    )


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    rows = [
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://one.example",
            pulse_id="pulse-1",
            pulse_name="Pulse One",
            is_aggregator=True,
            source="feed-a",
            source_url="https://feed-a.example/one",
        ),
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://two.example",
            pulse_id="pulse-2",
            pulse_name="Pulse Two",
            is_aggregator=False,
            source="feed-b",
            source_url="https://feed-b.example/two",
        ),
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://three.example",
            pulse_id="pulse-3",
            pulse_name="Pulse Three",
            is_aggregator=False,
            source="feed-a",
            source_url="https://feed-a.example/three",
        ),
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-4",
            pulse_name="Pulse Four",
            is_aggregator=False,
            source="feed-a",
            source_url="https://feed-a.example/ip",
        ),
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id="pulse-5",
            pulse_name="Pulse Five",
            is_aggregator=True,
            source="feed-b",
            source_url="https://feed-b.example/ip",
        ),
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.test",
            pulse_id="pulse-6",
            pulse_name="Pulse Six",
            is_aggregator=False,
            source="feed-b",
            source_url="https://feed-b.example/domain",
        ),
    ]

    with session_factory() as session:
        session.add_all(rows)
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session() -> Generator[Session, None, None]:
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/threat-intel/aggregator-mix")
        assert response.status_code == 200
        payload = response.json()
        by_type = {
            item["indicator_type"]: item
            for item in payload["indicator_types"]
        }
        assert {"url", "ip", "domain"}.issubset(by_type)
        for item in by_type.values():
            assert item["aggregator"] + item["non_aggregator"] == item["total"]
        assert by_type["url"]["total"] == 3

    print("PASS")