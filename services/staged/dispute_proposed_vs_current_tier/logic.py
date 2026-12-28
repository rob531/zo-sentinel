"""logic.py -- proposed dispute risk versus current server risk tier."""

from __future__ import annotations

from typing import Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


class CurrentTierMix(BaseModel):
    """Distribution of current registry tiers for a proposed risk value."""

    tier: str
    count: int


class DisputeProposedVsCurrentTierBucket(BaseModel):
    """Aggregated disputes for one proposed overall risk value."""

    proposed_overall_risk: str
    disputes: int
    servers_with_mismatched_tier: int
    current_tier_mix: Dict[str, int]


class DisputeProposedVsCurrentTierResponse(BaseModel):
    """Response returned by the proposed-versus-current-tier endpoint."""

    buckets: List[DisputeProposedVsCurrentTierBucket]
    total: int


def compute_proposed_vs_current_tier(db: Session) -> Dict[str, object]:
    """Compute dispute counts and current registry-tier distributions."""
    rows = db.execute(
        select(
            McpScoreDispute.proposed_overall_risk,
            McpServerRegistry.risk_tier,
        )
        .select_from(McpScoreDispute)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
    ).all()

    buckets: Dict[str, Dict[str, object]] = {}

    for proposed_risk, current_tier in rows:
        proposed = str(proposed_risk)
        bucket = buckets.setdefault(
            proposed,
            {
                "disputes": 0,
                "servers_with_mismatched_tier": 0,
                "current_tier_mix": {},
            },
        )

        bucket["disputes"] = int(bucket["disputes"]) + 1

        if current_tier is not None and current_tier != proposed_risk:
            bucket["servers_with_mismatched_tier"] = (
                int(bucket["servers_with_mismatched_tier"]) + 1
            )

        tier_key = current_tier or "unknown"
        tier_mix = bucket["current_tier_mix"]
        assert isinstance(tier_mix, dict)
        tier_mix[tier_key] = int(tier_mix.get(tier_key, 0)) + 1

    output_buckets = []
    for proposed in sorted(buckets):
        bucket = buckets[proposed]
        tier_mix = bucket["current_tier_mix"]
        assert isinstance(tier_mix, dict)
        output_buckets.append(
            {
                "proposed_overall_risk": proposed,
                "disputes": int(bucket["disputes"]),
                "servers_with_mismatched_tier": int(
                    bucket["servers_with_mismatched_tier"]
                ),
                "current_tier_mix": {
                    tier: int(count) for tier, count in sorted(tier_mix.items())
                },
            }
        )

    return {
        "buckets": output_buckets,
        "total": sum(int(bucket["disputes"]) for bucket in buckets.values()),
    }


router = APIRouter(prefix="/api")


@router.get(
    "/disputes/proposed-vs-current-tier",
    response_model=DisputeProposedVsCurrentTierResponse,
)
def proposed_vs_current_tier(
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """Return dispute counts grouped by proposed risk and current tier."""
    return compute_proposed_vs_current_tier(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    test_session_factory = sessionmaker(bind=test_engine)
    test_session = test_session_factory()

    test_session.add_all(
        [
            McpServerRegistry(
                server_id="self-test-caution-1",
                risk_tier="CAUTION_LIMITED",
                verdict="CAUTION_LIMITED",
                trust_score=70.0,
            ),
            McpServerRegistry(
                server_id="self-test-caution-2",
                risk_tier="CAUTION_LIMITED",
                verdict="CAUTION_LIMITED",
                trust_score=70.0,
            ),
            McpServerRegistry(
                server_id="self-test-matching",
                risk_tier="HIGH_RISK_ISOLATED",
                verdict="HIGH_RISK_ISOLATED",
                trust_score=90.0,
            ),
            McpScoreDispute(
                server_id="self-test-caution-1",
                proposed_overall_risk="HIGH_RISK_ISOLATED",
                reason_category="TIER_REVIEW",
                explanation="Proposed risk differs from the current registry tier.",
                submitted_by="self-test",
            ),
            McpScoreDispute(
                server_id="self-test-caution-2",
                proposed_overall_risk="HIGH_RISK_ISOLATED",
                reason_category="TIER_REVIEW",
                explanation="Proposed risk differs from the current registry tier.",
                submitted_by="self-test",
            ),
            McpScoreDispute(
                server_id="self-test-matching",
                proposed_overall_risk="HIGH_RISK_ISOLATED",
                reason_category="TIER_REVIEW",
                explanation="Proposed risk agrees with the current registry tier.",
                submitted_by="self-test",
            ),
        ]
    )
    test_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_session

    response = TestClient(test_app).get(
        "/api/disputes/proposed-vs-current-tier"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["buckets"]) == 1
    assert payload["buckets"][0]["disputes"] == 3
    assert payload["buckets"][0]["servers_with_mismatched_tier"] == 2
    assert payload["total"] == 3

    print("PASS")