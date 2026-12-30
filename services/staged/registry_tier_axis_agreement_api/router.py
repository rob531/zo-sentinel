"""HTTP surface for registry tier and LLM overall-risk agreement."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tier_axis_agreement

router = APIRouter(prefix="/api", tags=["registry"])


class TierAxisAgreementResponse(BaseModel):
    servers_scored: int
    agreement: int
    disagreement: int
    agreement_rate: float
    crosstab: dict[str, dict[str, int]]


@router.get(
    "/registry/tier-axis-agreement",
    response_model=TierAxisAgreementResponse,
)
def get_tier_axis_agreement(
    db: Session = Depends(get_session),
) -> TierAxisAgreementResponse:
    result = tier_axis_agreement(db)
    return TierAxisAgreementResponse(
        servers_scored=result["servers_scored"],
        agreement=result["agreement"],
        disagreement=result["disagreement"],
        agreement_rate=result["agreement_rate"],
        crosstab=result["crosstab"],
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpLlmAxisScore, McpServerRegistry

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    McpLlmAxisScore.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine)

    db = TestingSession()
    db.add_all(
        [
            McpServerRegistry(
                server_id="server-1",
                name="Server 1",
                risk_tier="low",
                verdict="accept",
                trust_score=0.9,
                confidence=0.9,
            ),
            McpServerRegistry(
                server_id="server-2",
                name="Server 2",
                risk_tier="medium",
                verdict="accept",
                trust_score=0.8,
                confidence=0.8,
            ),
            McpServerRegistry(
                server_id="server-3",
                name="Server 3",
                risk_tier="high",
                verdict="reject",
                trust_score=0.4,
                confidence=0.7,
            ),
        ]
    )
    db.flush()
    db.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="server-1",
                axis_name="overall_risk",
                label="low",
                model_version="test-model",
                p_top=0.8,
            ),
            McpLlmAxisScore(
                id=2,
                server_id="server-2",
                axis_name="overall_risk",
                label="medium",
                model_version="test-model",
                p_top=0.8,
            ),
            McpLlmAxisScore(
                id=3,
                server_id="server-3",
                axis_name="overall_risk",
                label="low",
                model_version="test-model",
                p_top=0.8,
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router)

    response = TestClient(that_app).get("/api/registry/tier-axis-agreement")
    assert response.status_code == 200
    payload = response.json()
    assert payload["servers_scored"] == 3
    assert payload["agreement"] == 2
    assert payload["disagreement"] == 1
    assert 0.6 <= payload["agreement_rate"] <= 0.7
    assert payload["crosstab"]["high"]["low"] == 1
    print("PASS")