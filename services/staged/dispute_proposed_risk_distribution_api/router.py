"""HTTP surface for dispute proposed-risk distribution."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpScoreDispute

from .logic import proposed_risk_distribution

router = APIRouter(prefix="/api", tags=["disputes"])


class ProposedRiskDistributionRow(BaseModel):
    proposed_overall_risk: str | float | int | None
    status: str
    count: int


class ProposedRiskDistributionResponse(BaseModel):
    total: int
    by_status: dict[str, int]
    by_proposed_risk: dict[str, int]
    rows: list[ProposedRiskDistributionRow]


@router.get(
    "/disputes/proposed-risk-distribution",
    response_model=ProposedRiskDistributionResponse,
)
def get_proposed_risk_distribution(
    db: Session = Depends(get_session),
) -> ProposedRiskDistributionResponse:
    result = proposed_risk_distribution(db)
    return ProposedRiskDistributionResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI

    engine = __import__("sqlalchemy").create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpScoreDispute(
                server_id=1,
                submitted_by="self-test",
                proposed_overall_risk=0.25,
                reason_category="test",
                explanation="self-test dispute",
                status="pending",
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by="self-test",
                proposed_overall_risk=0.25,
                reason_category="test",
                explanation="self-test dispute",
                status="resolved",
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by="self-test",
                proposed_overall_risk=0.75,
                reason_category="test",
                explanation="self-test dispute",
                status="pending",
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by="self-test",
                proposed_overall_risk=0.75,
                reason_category="test",
                explanation="self-test dispute",
                status="resolved",
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        session = sessionmaker(bind=engine)()
        try:
            yield session
        finally:
            session.close()

    self_test_app = FastAPI()
    self_test_app.include_router(router)
    self_test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(self_test_app).get(
        "/api/disputes/proposed-risk-distribution"
    )
    response.raise_for_status()
    payload: dict[str, Any] = response.json()
    assert payload["total"] == 4
    assert sum(payload["by_status"].values()) == payload["total"]
    assert all(count >= 1 for count in payload["by_status"].values())
    assert all(count >= 1 for count in payload["by_proposed_risk"].values())
    assert all(row["count"] >= 1 for row in payload["rows"])
    print("PASS")