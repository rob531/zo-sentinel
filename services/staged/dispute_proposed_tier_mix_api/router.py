"""HTTP surface for proposed dispute tier-mix reporting."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import get_proposed_tier_mix

router = APIRouter(
    prefix="/api/disputes/proposed-tier-mix",
    tags=["disputes"],
)


class ProposedTierMixGroup(BaseModel):
    proposed_overall_risk: float | int
    dispute_count: int
    server_count: int
    first_created_at: datetime | None
    last_created_at: datetime | None


class ProposedTierMixTotals(BaseModel):
    open_total: int
    group_count: int


class ProposedTierMixResponse(BaseModel):
    totals: ProposedTierMixTotals
    groups: list[ProposedTierMixGroup]


@router.get("", response_model=ProposedTierMixResponse)
def get_proposed_tier_mix_response(
    db: Session = Depends(get_session),
) -> ProposedTierMixResponse:
    result: dict[str, Any] = get_proposed_tier_mix(db)
    groups = result.get("groups", [])
    totals = result.get("totals", {})
    open_total = totals.get("open_total", result.get("open_total", 0))
    return ProposedTierMixResponse(
        totals=ProposedTierMixTotals(
            open_total=open_total,
            group_count=len(groups),
        ),
        groups=groups,
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_app = FastAPI()
    that_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session() -> Any:
        with testing_session() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with testing_session() as session:
        session.add_all(
            [
                McpScoreDispute(
                    server_id="server-1",
                    submitted_by="user-1",
                    proposed_overall_risk=0.8,
                    reason_category="scoring",
                    status="open",
                    explanation="First open dispute",
                ),
                McpScoreDispute(
                    server_id="server-2",
                    submitted_by="user-1",
                    proposed_overall_risk=1.2,
                    reason_category="scoring",
                    status="open",
                    explanation="Second open dispute",
                ),
                McpScoreDispute(
                    server_id="server-2",
                    submitted_by="user-2",
                    proposed_overall_risk=1.2,
                    reason_category="scoring",
                    status="resolved",
                    explanation="Resolved dispute",
                ),
                McpScoreDispute(
                    server_id="server-3",
                    submitted_by="user-2",
                    proposed_overall_risk=2.0,
                    reason_category="scoring",
                    status="open",
                    explanation="Third open dispute",
                ),
                McpScoreDispute(
                    server_id="server-4",
                    submitted_by="user-3",
                    proposed_overall_risk=2.0,
                    reason_category="scoring",
                    status="rejected",
                    explanation="Rejected dispute",
                ),
            ]
        )
        session.commit()

    with TestClient(that_app) as client:
        response = client.get("/api/disputes/proposed-tier-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["group_count"] == 3
        assert payload["totals"]["open_total"] == 3
        assert len(payload["groups"]) == 3

    print("PASS")