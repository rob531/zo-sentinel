"""Data and computation layer for the registry confidence profile endpoint."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

router = APIRouter(prefix="/api", tags=["registry"])


class ConfidenceBucket(BaseModel):
    bucket: str
    count: int
    tier_counts: Dict[str, int]


class ConfidenceProfileResponse(BaseModel):
    buckets: List[ConfidenceBucket]
    tier_means: Dict[str, float]
    unassayed: int
    total_servers: int
    generated_at: str


def _bucket_for_confidence(confidence: float) -> str:
    if confidence <= 0.2:
        return "0.0-0.2"
    if confidence <= 0.4:
        return "0.2-0.4"
    if confidence <= 0.6:
        return "0.4-0.6"
    if confidence <= 0.8:
        return "0.6-0.8"
    return "0.8-1.0"


def build_confidence_profile(db: Session) -> ConfidenceProfileResponse:
    """Build the confidence distribution from real registry rows."""
    rows = db.execute(
        select(McpServerRegistry.confidence, McpServerRegistry.risk_tier)
    ).all()

    bucket_order = [
        "0.0-0.2",
        "0.2-0.4",
        "0.4-0.6",
        "0.6-0.8",
        "0.8-1.0",
        "unassayed",
    ]
    bucket_counts = {bucket: 0 for bucket in bucket_order}
    bucket_tiers = {bucket: {} for bucket in bucket_order}
    tier_sums: Dict[str, float] = {}
    tier_values: Dict[str, int] = {}

    for confidence, risk_tier in rows:
        tier = risk_tier or "unknown"
        if confidence is None:
            bucket = "unassayed"
        else:
            bucket = _bucket_for_confidence(float(confidence))
            value = float(confidence)
            tier_sums[tier] = tier_sums.get(tier, 0.0) + value
            tier_values[tier] = tier_values.get(tier, 0) + 1

        bucket_counts[bucket] += 1
        bucket_tiers[bucket][tier] = bucket_tiers[bucket].get(tier, 0) + 1

    tier_means = {
        tier: tier_sums[tier] / tier_values[tier]
        for tier in tier_sums
    }

    return ConfidenceProfileResponse(
        buckets=[
            ConfidenceBucket(
                bucket=bucket,
                count=bucket_counts[bucket],
                tier_counts=bucket_tiers[bucket],
            )
            for bucket in bucket_order
        ],
        tier_means=tier_means,
        unassayed=bucket_counts["unassayed"],
        total_servers=len(rows),
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


@router.get(
    "/registry/confidence-profile",
    response_model=ConfidenceProfileResponse,
)
def confidence_profile(
    db: Session = Depends(get_session),
) -> ConfidenceProfileResponse:
    return build_confidence_profile(db)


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
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as seed_session:
        seed_session.add_all(
            [
                McpServerRegistry(
                    server_id="confidence-low",
                    confidence=0.1,
                    risk_tier="CAUTION_LIMITED",
                ),
                McpServerRegistry(
                    server_id="confidence-mid",
                    confidence=0.5,
                    risk_tier="STANDARD",
                ),
                McpServerRegistry(
                    server_id="confidence-high",
                    confidence=0.9,
                    risk_tier="STANDARD",
                ),
                McpServerRegistry(
                    server_id="confidence-null",
                    confidence=None,
                    risk_tier="CAUTION_LIMITED",
                ),
            ]
        )
        seed_session.commit()

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        with TestSession() as test_session:
            yield test_session

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/registry/confidence-profile")
        assert response.status_code == 200
        payload = response.json()
        assert sum(bucket["count"] for bucket in payload["buckets"]) == 4
        assert payload["total_servers"] == 4
        assert payload["unassayed"] == 1
        unassayed = next(
            bucket for bucket in payload["buckets"] if bucket["bucket"] == "unassayed"
        )
        assert unassayed["count"] == 1
        assert "CAUTION_LIMITED" in payload["tier_means"]
        assert "STANDARD" in payload["tier_means"]

    print("PASS")