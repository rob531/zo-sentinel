"""logic.py -- registry verdict consistency computation over the real app models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


# The p_top thresholds used by the scoring consumer's risk-tier map.
RISK_TIER_MAP = {
    "critical": 0.90,
    "high": 0.70,
    "medium": 0.40,
    "low": 0.00,
}


def derive_risk_tier(p_top: Optional[float]) -> Optional[str]:
    """Derive a registry risk tier from an overall-risk score."""
    if p_top is None:
        return None
    score = float(p_top)
    for tier, minimum in RISK_TIER_MAP.items():
        if score >= minimum:
            return tier
    return "low"


def _latest_overall_scores(db: Session) -> Dict[str, float]:
    """Return the newest overall_risk score for each server."""
    ranked = (
        select(
            McpLlmAxisScore.server_id.label("server_id"),
            McpLlmAxisScore.p_top.label("p_top"),
            func.row_number()
            .over(
                partition_by=McpLlmAxisScore.server_id,
                order_by=(
                    McpLlmAxisScore.scored_at.desc().nulls_last(),
                    McpLlmAxisScore.id.desc(),
                ),
            )
            .label("row_number"),
        )
        .where(McpLlmAxisScore.axis_name == "overall_risk")
        .subquery()
    )
    rows = db.execute(
        select(ranked.c.server_id, ranked.c.p_top).where(ranked.c.row_number == 1)
    ).all()
    return {
        str(server_id): float(p_top)
        for server_id, p_top in rows
        if p_top is not None
    }


def get_verdict_consistency(db: Session) -> Dict[str, Any]:
    """Compare stored registry tiers with tiers derived from newest p_top scores."""
    registry_rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
        )
    ).all()
    latest_scores = _latest_overall_scores(db)

    checked = 0
    consistent = 0
    inconsistent = 0
    pair_counts: Dict[tuple[str, str], int] = {}
    samples: List[Dict[str, Any]] = []

    for server_id, verdict, risk_tier in registry_rows:
        checked += 1
        stored_verdict = str(verdict) if verdict is not None else "unknown"
        stored_tier = str(risk_tier) if risk_tier is not None else "unknown"
        p_top = latest_scores.get(str(server_id))
        derived_tier = derive_risk_tier(p_top)

        if derived_tier is None:
            continue

        pair = (stored_verdict, stored_tier)
        pair_counts[pair] = pair_counts.get(pair, 0) + 1
        if stored_tier == derived_tier:
            consistent += 1
        else:
            inconsistent += 1

        if len(samples) < 25:
            samples.append(
                {
                    "server_id": str(server_id),
                    "verdict": stored_verdict,
                    "risk_tier": stored_tier,
                    "derived_tier": derived_tier,
                    "p_top": float(p_top),
                }
            )

    by_pair = [
        {"verdict": verdict, "tier": tier, "count": count}
        for (verdict, tier), count in sorted(pair_counts.items())
    ]

    return {
        "checked": checked,
        "consistent": consistent,
        "inconsistent": inconsistent,
        "by_pair": by_pair,
        "samples": samples,
    }


def registry_verdict_consistency(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """FastAPI dependency wrapper for the consistency computation."""
    return get_verdict_consistency(db)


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
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    test_db.add_all(
        [
            McpServerRegistry(
                server_id="consistent-server",
                verdict="approved",
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="inconsistent-server",
                verdict="blocked",
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="unclassified-server",
                verdict="approved",
                risk_tier="medium",
            ),
        ]
    )
    test_db.add(
        McpLlmAxisScore(
            id=1,
            server_id="consistent-server",
            axis_name="overall_risk",
            model_version="self-test",
            p_top=0.10,
            scored_at=datetime.now(timezone.utc),
        )
    )
    test_db.add(
        McpLlmAxisScore(
            id=2,
            server_id="inconsistent-server",
            axis_name="overall_risk",
            model_version="self-test",
            p_top=0.95,
            scored_at=datetime.now(timezone.utc),
        )
    )
    test_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/verdict-consistency")
    def _registry_verdict_consistency(db: Session = Depends(get_session)):
        return get_verdict_consistency(db)

    test_app.dependency_overrides[get_session] = lambda: test_db
    response = TestClient(test_app).get("/api/registry/verdict-consistency")
    assert response.status_code == 200
    payload = response.json()
    assert payload["checked"] == 3
    assert payload["inconsistent"] == 1
    assert any(
        pair["verdict"] == "blocked" and pair["tier"] == "low"
        for pair in payload["by_pair"]
    )
    print("PASS")