"""HTTP surface for the registry risk-tier/verdict matrix service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import risk_tier_verdict_matrix

router = APIRouter(prefix="/api", tags=["registry_risk_tier_verdict_matrix"])


class RiskTierVerdictCell(BaseModel):
    risk_tier: str
    verdict: str
    count: int


class RiskTierVerdictTotals(BaseModel):
    servers: int
    cells: int


class RiskTierVerdictMatrixResponse(BaseModel):
    rows: list[RiskTierVerdictCell]
    totals: RiskTierVerdictTotals
    generated_at: datetime


@router.get(
    "/registry/risk-tier-verdict-matrix",
    response_model=RiskTierVerdictMatrixResponse,
)
def get_risk_tier_verdict_matrix(
    db: Session = Depends(get_session),
) -> RiskTierVerdictMatrixResponse:
    result = risk_tier_verdict_matrix(db)
    if isinstance(result, dict):
        return RiskTierVerdictMatrixResponse(**result)
    return RiskTierVerdictMatrixResponse(**result.model_dump())


def _self_test() -> None:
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
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="matrix-1",
                    registry_source="test",
                    risk_tier="LOW",
                    verdict="PASS",
                ),
                McpServerRegistry(
                    server_id="matrix-2",
                    registry_source="test",
                    risk_tier="LOW",
                    verdict="PASS",
                ),
                McpServerRegistry(
                    server_id="matrix-3",
                    registry_source="test",
                    risk_tier="LOW",
                    verdict="FAIL",
                ),
                McpServerRegistry(
                    server_id="matrix-4",
                    registry_source="test",
                    risk_tier="HIGH",
                    verdict="PASS",
                ),
                McpServerRegistry(
                    server_id="matrix-5",
                    registry_source="test",
                    risk_tier=None,
                    verdict="FAIL",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/risk-tier-verdict-matrix")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["rows"]) >= 3, payload
        cells = {
            (row["risk_tier"], row["verdict"]): row["count"]
            for row in payload["rows"]
        }
        assert cells[("LOW", "PASS")] == 2, payload
        assert cells[("UNSET", "FAIL")] == 1, payload

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()