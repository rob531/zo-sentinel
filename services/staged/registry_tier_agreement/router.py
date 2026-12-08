"""HTTP surface for registry tier agreement checks."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

from .logic import tier_agreement

router = APIRouter(prefix="/api/scoring", tags=["scoring"])


class TierDisagreement(BaseModel):
    server_id: str
    name: str | None = None
    stored_tier: str
    derived_tier: str
    p_top: float


class TierAgreementResponse(BaseModel):
    checked: int
    agree: int
    disagree: int
    disagreements: list[TierDisagreement]
    stored_tier_counts: dict[str, int]


def _as_dict(result: Any) -> dict[str, Any]:
    if isinstance(result, dict):
        return result
    if hasattr(result, "model_dump"):
        return result.model_dump()
    if hasattr(result, "__dict__"):
        return vars(result)
    raise TypeError("Tier agreement logic did not return a mapping")


@router.get("/tier-agreement", response_model=TierAgreementResponse)
def get_tier_agreement(db: Session = Depends(get_session)) -> TierAgreementResponse:
    result = _as_dict(tier_agreement(db))
    counts = result.get(
        "stored_tier_counts",
        result.get("tier_counts", result.get("by_stored_tier", {})),
    )
    return TierAgreementResponse(
        checked=int(result.get("checked", 0)),
        agree=int(result.get("agree", 0)),
        disagree=int(result.get("disagree", 0)),
        disagreements=result.get("disagreements", []),
        stored_tier_counts=counts,
    )


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as SqlalchemySession
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)

    with SqlalchemySession(engine) as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="matching-server",
                    name="Matching Server",
                    risk_tier="HIGH",
                    verdict="allow",
                ),
                McpServerRegistry(
                    server_id="disagreeing-server",
                    name="Disagreeing Server",
                    risk_tier="HIGH",
                    verdict="review",
                ),
                McpServerRegistry(
                    server_id="unscored-server",
                    name="Unscored Server",
                    risk_tier="MEDIUM",
                    verdict="allow",
                ),
                McpLlmAxisScore(
                    id=1,
                    server_id="matching-server",
                    axis_name="overall_risk",
                    model_version="self-test",
                    p_top=0.90,
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="disagreeing-server",
                    axis_name="overall_risk",
                    model_version="self-test",
                    p_top=0.20,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SqlalchemySession(engine) as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/scoring/tier-agreement")

    assert response.status_code == 200
    payload = response.json()
    assert payload["checked"] == 2
    assert payload["agree"] == 1
    assert payload["disagree"] == 1
    assert any(
        item["server_id"] == "disagreeing-server"
        for item in payload["disagreements"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()