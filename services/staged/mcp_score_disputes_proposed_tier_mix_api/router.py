"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` and delegates to the service logic through a relative import.
"""
from __future__ import annotations

from collections.abc import Mapping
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


class ProposedTierCount(BaseModel):
    tier: str
    count: int


class ProposedAxisCount(BaseModel):
    axis: str
    count: int


class ProposedTierMixResponse(BaseModel):
    total: int
    by_proposed_tier: list[ProposedTierCount]
    top_proposed_axes: list[ProposedAxisCount]


def _count_rows(value: Any, name: str) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        return [{"tier": str(key), "count": int(count)} for key, count in value.items()]
    rows: list[dict[str, Any]] = []
    for item in value:
        if isinstance(item, Mapping):
            if name == "tier":
                key = item.get("tier", item.get("proposed_overall_risk", ""))
            else:
                key = item.get("axis", item.get("name", ""))
            rows.append({name: str(key), "count": int(item.get("count", 0))})
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            rows.append({name: str(item[0]), "count": int(item[1])})
    return rows


def _response_from_logic(result: Any) -> ProposedTierMixResponse:
    if isinstance(result, Mapping):
        tier_value = result.get(
            "by_proposed_tier",
            result.get("tier_counts", result.get("by_tier", [])),
        )
        axis_value = result.get(
            "top_proposed_axes",
            result.get("proposed_axes", result.get("axis_counts", [])),
        )
        total = result.get("total")
    elif isinstance(result, (tuple, list)) and len(result) >= 2:
        tier_value, axis_value = result[0], result[1]
        total = None
    else:
        tier_value, axis_value, total = [], [], None

    by_proposed_tier = _count_rows(tier_value, "tier")
    top_proposed_axes = _count_rows(axis_value, "axis")
    if total is None:
        total = sum(row["count"] for row in by_proposed_tier)

    return ProposedTierMixResponse(
        total=int(total),
        by_proposed_tier=[ProposedTierCount(**row) for row in by_proposed_tier],
        top_proposed_axes=[ProposedAxisCount(**row) for row in top_proposed_axes],
    )


@router.get("", response_model=ProposedTierMixResponse)
def get_proposed_tier_mix_endpoint(
    db: Session = Depends(get_session),
) -> ProposedTierMixResponse:
    return _response_from_logic(get_proposed_tier_mix(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    test_db.add_all(
        [
            McpScoreDispute(
                explanation="High tier dispute",
                proposed_axes=["auth_strength"],
                proposed_overall_risk="HIGH",
                reason_category="risk_review",
                server_id=1,
                submitted_by=1,
                status="OPEN",
            ),
            McpScoreDispute(
                explanation="Another high tier dispute",
                proposed_axes=["auth_strength"],
                proposed_overall_risk="HIGH",
                reason_category="risk_review",
                server_id=2,
                submitted_by=1,
                status="OPEN",
            ),
            McpScoreDispute(
                explanation="Low tier dispute",
                proposed_axes=["auth_strength"],
                proposed_overall_risk="LOW",
                reason_category="risk_review",
                server_id=3,
                submitted_by=1,
                status="OPEN",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_db

    with TestClient(test_app) as client:
        response = client.get("/api/disputes/proposed-tier-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert any(
            bucket["tier"] == "HIGH" and bucket["count"] == 2
            for bucket in payload["by_proposed_tier"]
        )
        assert payload["top_proposed_axes"][0]["axis"] == "auth_strength"

    print("PASS")