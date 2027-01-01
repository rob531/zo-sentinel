"""HTTP surface for registry risk-tier null-rate reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import risk_tier_null_rate

router = APIRouter(
    prefix="/api/registry",
    tags=["registry"],
)


class RegistrySourceNullRate(BaseModel):
    registry_source: str
    total: int
    untiered: int
    null_rate: float
    mean_days_since_assessment: float | None
    verdicts: list[str]


class RiskTierNullRateResponse(BaseModel):
    total_servers: int
    tiered: int
    untiered: int
    null_rate: float
    by_source: list[RegistrySourceNullRate]


@router.get(
    "/risk-tier-null-rate",
    response_model=RiskTierNullRateResponse,
)
def get_risk_tier_null_rate(
    registry_source: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1),
    db: Session = Depends(get_session),
) -> RiskTierNullRateResponse:
    result = risk_tier_null_rate(
        db,
        registry_source=registry_source,
        limit=limit,
    )
    return RiskTierNullRateResponse(**result)


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        assessed_at = datetime.now(timezone.utc) - timedelta(days=1)
        session.add_all(
            [
                McpServerRegistry(
                    server_id="tiered-1",
                    name="Tiered One",
                    registry_source="source-a",
                    risk_tier="low",
                    trust_score=0.9,
                    verdict="approved",
                    last_assessed=assessed_at,
                ),
                McpServerRegistry(
                    server_id="tiered-2",
                    name="Tiered Two",
                    registry_source="source-b",
                    risk_tier="high",
                    trust_score=0.4,
                    verdict="rejected",
                    last_assessed=assessed_at,
                ),
                McpServerRegistry(
                    server_id="untiered-1",
                    name="Untiered One",
                    registry_source="source-a",
                    risk_tier=None,
                    trust_score=0.5,
                    verdict="pending",
                    last_assessed=assessed_at,
                ),
                McpServerRegistry(
                    server_id="untiered-2",
                    name="Untiered Two",
                    registry_source="source-b",
                    risk_tier="",
                    trust_score=0.6,
                    verdict="pending",
                    last_assessed=assessed_at,
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_get_session():
            yield session

        test_app.dependency_overrides[get_session] = override_get_session

        with TestClient(test_app) as client:
            response = client.get("/api/registry/risk-tier-null-rate")
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["untiered"] == 2, payload
            assert payload["null_rate"] == 50.0, payload
            assert len(payload["by_source"]) == 2, payload

    print("PASS")