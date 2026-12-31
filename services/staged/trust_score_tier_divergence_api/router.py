"""HTTP surface for trust-score and risk-tier divergence reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import trust_score_tier_divergence

router = APIRouter(prefix="/api", tags=["trust-score-tier-divergence"])


class TrustTierPair(BaseModel):
    risk_tier: str
    trust_band: str
    count: int


class DivergentServer(BaseModel):
    server_id: str
    name: str
    trust_score: float
    risk_tier: str
    trust_band: str


class TrustScoreTierDivergenceResponse(BaseModel):
    total: int
    pairs: list[TrustTierPair]
    divergent_servers: list[DivergentServer]
    divergence_count: int


@router.get(
    "/registry/trust-tier-divergence",
    response_model=TrustScoreTierDivergenceResponse,
)
def get_trust_score_tier_divergence(
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_session),
) -> TrustScoreTierDivergenceResponse:
    result = trust_score_tier_divergence(db, limit=limit)
    return TrustScoreTierDivergenceResponse.model_validate(result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_session:
        test_session.add_all(
            [
                McpServerRegistry(
                    server_id="matching-high",
                    name="Matching high",
                    trust_score=85.0,
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="matching-medium",
                    name="Matching medium",
                    trust_score=55.0,
                    risk_tier="MEDIUM",
                ),
                McpServerRegistry(
                    server_id="matching-low",
                    name="Matching low",
                    trust_score=20.0,
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="deliberately-diverging",
                    name="Deliberately diverging",
                    trust_score=90.0,
                    risk_tier="LOW",
                ),
            ]
        )
        test_session.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_get_session():
            yield test_session

        test_app.dependency_overrides[get_session] = override_get_session

        response = TestClient(test_app).get(
            "/api/registry/trust-tier-divergence",
            params={"limit": 100},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert "pairs" in payload
        assert "divergence_count" in payload
        assert "deliberately-diverging" in {
            server["server_id"] for server in payload["divergent_servers"]
        }

    print("PASS")