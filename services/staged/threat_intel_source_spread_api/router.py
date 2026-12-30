"""router.py -- the service's HTTP surface.

Exposes the threat-intelligence source-spread endpoint and delegates data access
to the service's logic module.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import source_spread

router = APIRouter(prefix="/api", tags=["threat-intel"])


class SourceSpreadEntry(BaseModel):
    source: str
    count: int
    distinct_indicator_types: int
    latest_fetched_at: str | None


class IndicatorTypeSpreadEntry(BaseModel):
    indicator_type: str
    count: int


class SourceSpreadResponse(BaseModel):
    total_refs: int
    aggregator_ratio: float
    sources: list[SourceSpreadEntry]
    indicator_types: list[IndicatorTypeSpreadEntry]


def _normalise_payload(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        result = dict(payload)
    else:
        result = {
            "total_refs": payload[0],
            "aggregator_ratio": payload[1],
            "sources": payload[2],
            "indicator_types": payload[3],
        }

    sources = []
    for entry in result.get("sources", []):
        item = dict(entry)
        if isinstance(item.get("latest_fetched_at"), datetime):
            item["latest_fetched_at"] = item["latest_fetched_at"].isoformat()
        sources.append(item)
    result["sources"] = sorted(
        sources,
        key=lambda item: (-item["count"], item["source"]),
    )
    result["indicator_types"] = sorted(
        result.get("indicator_types", []),
        key=lambda item: (-item["count"], item["indicator_type"]),
    )
    return result


@router.get(
    "/threat-intel/source-spread",
    response_model=SourceSpreadResponse,
)
def get_source_spread(db: Session = Depends(get_session)) -> SourceSpreadResponse:
    payload = _normalise_payload(source_spread(db))
    return SourceSpreadResponse(**payload)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ThreatIntelRef

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    rows = [
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            pulse_name="Pulse one",
            pulse_created=datetime(2024, 1, 1),
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/1",
            fetched_at=datetime(2024, 1, 2),
        ),
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.com",
            pulse_id="pulse-2",
            pulse_name="Pulse two",
            pulse_created=datetime(2024, 1, 2),
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/2",
            fetched_at=datetime(2024, 1, 3),
        ),
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://bad.example",
            pulse_id="pulse-3",
            pulse_name="Pulse three",
            pulse_created=datetime(2024, 1, 3),
            is_aggregator=True,
            source="alpha",
            source_url="https://alpha.example/3",
            fetched_at=datetime(2024, 1, 4),
        ),
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="198.51.100.1",
            pulse_id="pulse-4",
            pulse_name="Pulse four",
            pulse_created=datetime(2024, 1, 4),
            is_aggregator=False,
            source="beta",
            source_url="https://beta.example/1",
            fetched_at=datetime(2024, 1, 5),
        ),
    ]
    with testing_session() as db:
        db.add_all(rows)
        db.commit()

    def override_get_session():
        with testing_session() as db:
            yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/threat-intel/source-spread")
    assert response.status_code == 200
    body = response.json()
    assert body["total_refs"] == 4
    assert abs(body["aggregator_ratio"] - 0.25) <= 1e-6
    assert len(body["sources"]) == 2
    assert body["sources"][0]["count"] == 3
    print("PASS")


if __name__ == "__main__":
    _self_test()