"""HTTP surface for the score-dispute reason-category mix service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry

from .logic import reason_category_mix

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class ReasonCategoryCount(BaseModel):
    reason_category: str
    status: str
    count: int


class ReasonCategoryMixResponse(BaseModel):
    categories: list[ReasonCategoryCount]
    tier_mismatch_count: int
    unresolved: int
    median_age_hours: float


@router.get("/reason-category-mix", response_model=ReasonCategoryMixResponse)
def get_reason_category_mix(
    db: Session = Depends(get_session),
) -> ReasonCategoryMixResponse:
    result: Any = reason_category_mix(db)
    if isinstance(result, dict):
        data = result
    else:
        categories, tier_mismatch_count, unresolved, median_age_hours = result
        data = {
            "categories": categories,
            "tier_mismatch_count": tier_mismatch_count,
            "unresolved": unresolved,
            "median_age_hours": median_age_hours,
        }
    return ReasonCategoryMixResponse(**data)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, String
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpScoreDispute.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    risk_column = McpScoreDispute.__table__.c.proposed_overall_risk
    if isinstance(risk_column.type, String):
        server_one_risk = "high"
        server_two_risk = "low"
    else:
        server_one_risk = 0.9
        server_two_risk = 0.1

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="server-one",
                    name="server-one",
                    verdict="low",
                ),
                McpServerRegistry(
                    server_id="server-two",
                    name="server-two",
                    verdict="high",
                ),
                McpScoreDispute(
                    id=1,
                    server_id="server-one",
                    submitted_by="reviewer-one",
                    proposed_overall_risk=server_one_risk,
                    proposed_axes={},
                    reason_category="access_control",
                    explanation="First seeded dispute",
                    status="pending",
                    created_at=now - timedelta(hours=1),
                ),
                McpScoreDispute(
                    id=2,
                    server_id="server-one",
                    submitted_by="reviewer-one",
                    proposed_overall_risk=server_one_risk,
                    proposed_axes={},
                    reason_category="access_control",
                    explanation="Second seeded dispute",
                    status="resolved",
                    created_at=now - timedelta(hours=3),
                    resolved_at=now,
                ),
                McpScoreDispute(
                    id=3,
                    server_id="server-two",
                    submitted_by="reviewer-two",
                    proposed_overall_risk=server_two_risk,
                    proposed_axes={},
                    reason_category="performance",
                    explanation="Third seeded dispute",
                    status="pending",
                    created_at=now - timedelta(hours=5),
                ),
                McpScoreDispute(
                    id=4,
                    server_id="server-two",
                    submitted_by="reviewer-two",
                    proposed_overall_risk=server_two_risk,
                    proposed_axes={},
                    reason_category="performance",
                    explanation="Fourth seeded dispute",
                    status="resolved",
                    created_at=now - timedelta(hours=7),
                    resolved_at=now,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/disputes/reason-category-mix")

    assert response.status_code == 200, response.text
    payload = response.json()
    counts = {
        (item["reason_category"], item["status"]): item["count"]
        for item in payload["categories"]
    }
    assert counts == {
        ("access_control", "pending"): 1,
        ("access_control", "resolved"): 1,
        ("performance", "pending"): 1,
        ("performance", "resolved"): 1,
    }
    assert payload["tier_mismatch_count"] == 4
    assert payload["unresolved"] == 2
    assert isinstance(payload["median_age_hours"], (int, float))
    print("PASS")


if __name__ == "__main__":
    _self_test()