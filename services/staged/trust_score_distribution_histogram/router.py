"""HTTP surface for the trust score distribution histogram service."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry

try:
    from .logic import trust_score_histogram as _trust_score_histogram
except ImportError:
    try:
        from .logic import get_trust_score_histogram as _trust_score_histogram
    except ImportError:
        try:
            from .logic import get_trust_score_distribution as _trust_score_histogram
        except ImportError:
            from .logic import compute_trust_score_distribution as _trust_score_histogram

router = APIRouter(
    prefix="/api/registry",
    tags=["trust-score-histogram"],
)


class HistogramBucket(BaseModel):
    bucket_index: int
    lower: float
    upper: float
    count: int


class RiskTierCount(BaseModel):
    risk_tier: str
    count: int


class TrustScoreHistogramResponse(BaseModel):
    buckets: list[HistogramBucket]
    total_scored: int
    total_servers: int
    unscored: int
    by_tier: list[RiskTierCount]


@router.get(
    "/trust-score-histogram",
    response_model=TrustScoreHistogramResponse,
)
def get_trust_score_histogram(
    buckets: int = Query(default=10, ge=1),
    db: Session = Depends(get_session),
) -> TrustScoreHistogramResponse:
    result = _trust_score_histogram(db, buckets)
    if isinstance(result, BaseModel):
        return TrustScoreHistogramResponse.model_validate(result.model_dump())
    if hasattr(result, "model_dump"):
        return TrustScoreHistogramResponse.model_validate(result.model_dump())
    return TrustScoreHistogramResponse.model_validate(result)


if __name__ == "__main__":
    from fastapi import FastAPI

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="hist-1",
                    name="Server 1",
                    trust_score=5.0,
                    risk_tier="low",
                    verdict="approved",
                    registry_source="test",
                    last_assessed=datetime.utcnow(),
                ),
                McpServerRegistry(
                    server_id="hist-2",
                    name="Server 2",
                    trust_score=25.0,
                    risk_tier="medium",
                    verdict="approved",
                    registry_source="test",
                    last_assessed=datetime.utcnow(),
                ),
                McpServerRegistry(
                    server_id="hist-3",
                    name="Server 3",
                    trust_score=55.0,
                    risk_tier="medium",
                    verdict="review",
                    registry_source="test",
                    last_assessed=datetime.utcnow(),
                ),
                McpServerRegistry(
                    server_id="hist-4",
                    name="Server 4",
                    trust_score=75.0,
                    risk_tier="high",
                    verdict="review",
                    registry_source="test",
                    last_assessed=datetime.utcnow(),
                ),
                McpServerRegistry(
                    server_id="hist-5",
                    name="Server 5",
                    trust_score=95.0,
                    risk_tier="high",
                    verdict="approved",
                    registry_source="test",
                    last_assessed=datetime.utcnow(),
                ),
                McpServerRegistry(
                    server_id="hist-6",
                    name="Server 6",
                    trust_score=None,
                    risk_tier="unknown",
                    verdict="unscored",
                    registry_source="test",
                    last_assessed=datetime.utcnow(),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/registry/trust-score-histogram",
        params={"buckets": 10},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 6
    assert payload["unscored"] == 1
    assert sum(bucket["count"] for bucket in payload["buckets"]) == 5
    assert sum(tier["count"] for tier in payload["by_tier"]) == 6
    print("PASS")