"""HTTP router for threat intelligence source distribution."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

try:
    from .logic import source_distribution
except ImportError:
    from .logic import get_source_distribution as source_distribution

router = APIRouter(prefix="/api", tags=["threat-intel"])


class SourceCountResponse(BaseModel):
    source: str
    count: int
    aggregator_count: int


class SourceDistributionResponse(BaseModel):
    total: int
    sources: list[SourceCountResponse]


def _normalize_sources(raw_sources: Any) -> list[SourceCountResponse]:
    if isinstance(raw_sources, Mapping):
        entries: list[tuple[Any, Any]] = list(raw_sources.items())
    else:
        entries = [(None, item) for item in raw_sources or []]

    normalized: list[SourceCountResponse] = []
    for source_key, item in entries:
        if isinstance(item, Mapping):
            source = item.get("source", source_key)
            count = item.get("count", 0)
            aggregator_count = item.get(
                "aggregator_count", item.get("aggregators", 0)
            )
        elif isinstance(item, (tuple, list)):
            source = source_key if source_key is not None else item[0]
            count = item[1]
            aggregator_count = item[2] if len(item) > 2 else 0
        else:
            source = source_key
            count = item
            aggregator_count = 0

        normalized.append(
            SourceCountResponse(
                source=str(source) if source is not None else "unknown",
                count=int(count),
                aggregator_count=int(aggregator_count),
            )
        )

    return normalized


@router.get(
    "/threat-intel/source-distribution",
    response_model=SourceDistributionResponse,
)
def get_source_distribution(
    db: Session = Depends(get_session),
) -> SourceDistributionResponse:
    result = source_distribution(db)

    if isinstance(result, Mapping):
        raw_sources = result.get(
            "sources", result.get("by_source", result.get("source_counts", []))
        )
        total = result.get("total")
    elif isinstance(result, tuple) and len(result) == 2:
        total, raw_sources = result
    else:
        total = None
        raw_sources = result

    sources = _normalize_sources(raw_sources)
    if total is None:
        total = sum(item.count for item in sources)

    return SourceDistributionResponse(total=int(total), sources=sources)


def _self_test() -> None:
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
    testing_session = sessionmaker(bind=engine, autoflush=False)

    with testing_session() as db:
        for index, (source, is_aggregator) in enumerate(
            [
                ("alpha", False),
                ("alpha", False),
                ("alpha", True),
                ("beta", False),
                ("beta", False),
            ],
            start=1,
        ):
            db.add(
                ThreatIntelRef(
                    indicator_type="ip",
                    indicator_value=f"192.0.2.{index}",
                    pulse_id=f"pulse-{index}",
                    pulse_name=f"Pulse {index}",
                    source=source,
                    source_url=f"https://intel.example/{index}",
                    is_aggregator=is_aggregator,
                )
            )
        db.commit()

    def override_get_session():
        with testing_session() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/threat-intel/source-distribution")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total"] == 5, payload
        alpha = next(item for item in payload["sources"] if item["source"] == "alpha")
        assert alpha["count"] == 3, payload
        assert alpha["aggregator_count"] == 1, payload

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()