"""logic.py -- trust score and risk tier cross-tabulation for the registry."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


_BUCKETS = ("0-20", "20-40", "40-60", "60-80", "80-100")


def _bucket_for_score(trust_score: Any) -> str:
    """Return the trust-score bucket for a registry value."""
    if trust_score is None:
        return "null"
    if trust_score <= 20:
        return "0-20"
    if trust_score <= 40:
        return "20-40"
    if trust_score <= 60:
        return "40-60"
    if trust_score <= 80:
        return "60-80"
    if trust_score <= 100:
        return "80-100"
    return "out_of_range"


def trust_score_tier_cross(db: Session) -> Dict[str, Any]:
    """Cross-tabulate registry risk tiers against trust-score buckets."""
    rows = db.execute(
        select(McpServerRegistry.risk_tier, McpServerRegistry.trust_score)
    ).all()

    tier_counts: Dict[str, int] = {}
    matrix_counts: Dict[tuple[str, str], int] = {}
    null_trust_score_count = 0

    for risk_tier, trust_score in rows:
        tier = risk_tier or "unknown"
        bucket = _bucket_for_score(trust_score)

        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        key = (tier, bucket)
        matrix_counts[key] = matrix_counts.get(key, 0) + 1

        if trust_score is None:
            null_trust_score_count += 1

    tiers: List[Dict[str, Any]] = [
        {"risk_tier": tier, "count": tier_counts[tier]}
        for tier in sorted(tier_counts)
    ]

    matrix: List[Dict[str, Any]] = [
        {
            "risk_tier": tier,
            "bucket": bucket,
            "count": matrix_counts[(tier, bucket)],
        }
        for tier, bucket in sorted(matrix_counts)
    ]

    return {
        "total": len(rows),
        "tiers": tiers,
        "matrix": matrix,
        "null_trust_score_count": null_trust_score_count,
    }


def get_trust_score_tier_cross(db: Session) -> Dict[str, Any]:
    """Return the registry trust-score/risk-tier cross-tabulation."""
    return trust_score_tier_cross(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_app = FastAPI()
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, class_=Session)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/trust-score-tier-cross")
    def trust_score_tier_cross_endpoint(db: Session = Depends(get_session)):
        return get_trust_score_tier_cross(db)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="acceptance-high-risk",
                    name="Acceptance High Risk",
                    registry_source="acceptance",
                    risk_tier="HIGH_RISK_ISOLATED",
                    trust_score=5,
                ),
                McpServerRegistry(
                    server_id="acceptance-trusted",
                    name="Acceptance Trusted",
                    registry_source="acceptance",
                    risk_tier="TRUSTED_GENERAL",
                    trust_score=90,
                ),
                McpServerRegistry(
                    server_id="acceptance-null-score",
                    name="Acceptance Null Score",
                    registry_source="acceptance",
                    risk_tier="TRUSTED_GENERAL",
                    trust_score=None,
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/registry/trust-score-tier-cross")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert sum(item["count"] for item in payload["tiers"]) == 3
        assert {
            "risk_tier": "HIGH_RISK_ISOLATED",
            "bucket": "0-20",
            "count": 1,
        } in payload["matrix"]
        assert payload["null_trust_score_count"] == 1

    print("PASS")