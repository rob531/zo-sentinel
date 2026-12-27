"""HTTP surface for threat intelligence source distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import source_distribution

router = APIRouter(
    prefix="/api",
    tags=["threat-intel"],
)


class SourceDistributionItem(BaseModel):
    source: str
    ref_count: int
    indicator_count: int
    pulse_count: int


class SourceDistributionResponse(BaseModel):
    sources: list[SourceDistributionItem]
    total_sources: int
    total_refs: int


@router.get(
    "/threat-intel/refs/source-distribution",
    response_model=SourceDistributionResponse,
)
def get_source_distribution(
    db: Session = Depends(get_session),
) -> SourceDistributionResponse:
    result = source_distribution(db)

    if isinstance(result, dict):
        rows = result.get("sources", [])
        total_sources = result.get("total_sources", len(rows))
        total_refs = result.get(
            "total_refs",
            sum(int(row["ref_count"]) for row in rows),
        )
    else:
        rows = result
        total_sources = len(rows)
        total_refs = sum(int(row["ref_count"]) for row in rows)

    sources = [SourceDistributionItem.model_validate(row) for row in rows]
    return SourceDistributionResponse(
        sources=sources,
        total_sources=int(total_sources),
        total_refs=int(total_refs),
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ThreatIntelRef

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    test_db = TestSession()
    test_db.add_all(
        [
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example-one.test",
                pulse_id="pulse-otx-1",
                pulse_name="OTX Pulse 1",
                is_aggregator=False,
                source="otx",
                source_url="https://otx.example/1",
            ),
            ThreatIntelRef(
                indicator_type="ipv4",
                indicator_value="192.0.2.10",
                pulse_id="pulse-otx-2",
                pulse_name="OTX Pulse 2",
                is_aggregator=True,
                source="otx",
                source_url="https://otx.example/2",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example-two.test",
                pulse_id="pulse-other-1",
                pulse_name="Other Pulse 1",
                is_aggregator=False,
                source="other",
                source_url="https://other.example/1",
            ),
            ThreatIntelRef(
                indicator_type="ipv4",
                indicator_value="192.0.2.20",
                pulse_id="pulse-other-2",
                pulse_name="Other Pulse 2",
                is_aggregator=False,
                source="other",
                source_url="https://other.example/2",
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://third.example/one",
                pulse_id="pulse-third-1",
                pulse_name="Third Pulse 1",
                is_aggregator=False,
                source="third",
                source_url="https://third.example/1",
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://third.example/two",
                pulse_id="pulse-third-2",
                pulse_name="Third Pulse 2",
                is_aggregator=False,
                source="third",
                source_url="https://third.example/2",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/threat-intel/refs/source-distribution"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["sources"]) == 3
    assert next(
        item for item in payload["sources"] if item["source"] == "otx"
    )["ref_count"] == 2

    test_db.close()
    test_engine.dispose()
    print("PASS")