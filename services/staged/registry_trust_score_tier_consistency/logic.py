"""Trust-score and risk-tier consistency analysis over the real registry."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, FastAPI, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


LOW_TIER = 0
MEDIUM_TIER = 1
HIGH_TIER = 2


def _tier_rank(tier: Optional[str]) -> Optional[int]:
    """Map registry tier labels to LOW < MEDIUM < HIGH."""
    if not tier:
        return None
    name = tier.upper().replace("-", "_").replace(" ", "_")
    if "UNTRUSTED" in name:
        return HIGH_TIER
    if "LOW" in name or "TRUSTED" in name:
        return LOW_TIER
    if "MEDIUM" in name or name.startswith("MED_") or "_MED_" in name:
        return MEDIUM_TIER
    if "HIGH" in name or "CRITICAL" in name:
        return HIGH_TIER
    return None


def _score_band(trust_score: float, percent_scale: bool) -> int:
    high_cutoff = 70.0 if percent_scale else 0.70
    medium_cutoff = 40.0 if percent_scale else 0.40
    if trust_score >= high_cutoff:
        return HIGH_TIER
    if trust_score >= medium_cutoff:
        return MEDIUM_TIER
    return LOW_TIER


def _drift_magnitude(
    trust_score: float,
    actual_rank: int,
    percent_scale: bool,
) -> float:
    medium_cutoff = 40.0 if percent_scale else 0.40
    high_cutoff = 70.0 if percent_scale else 0.70
    if actual_rank == LOW_TIER:
        return max(0.0, trust_score - medium_cutoff)
    if actual_rank == MEDIUM_TIER:
        return max(0.0, trust_score - high_cutoff, medium_cutoff - trust_score)
    return max(0.0, medium_cutoff - trust_score)


def _registry_rows(db: Session) -> List[Any]:
    return list(
        db.execute(
            select(
                McpServerRegistry.server_id,
                McpServerRegistry.name,
                McpServerRegistry.trust_score,
                McpServerRegistry.risk_tier,
                McpServerRegistry.verdict,
                McpServerRegistry.last_assessed,
            )
        ).all()
    )


def compute_tier_consistency(db: Session, limit: int = 200) -> Dict[str, Any]:
    """Compute consistency bands and a bounded sample of drifted servers."""
    rows = _registry_rows(db)
    present_tiers = {
        row.risk_tier
        for row in rows
        if row.risk_tier
    }
    tier_ranks = {tier: _tier_rank(tier) for tier in present_tiers}

    scores = [
        float(row.trust_score)
        for row in rows
        if row.trust_score is not None
    ]
    percent_scale = any(abs(score) > 1.0 for score in scores)

    bands = {"consistent": 0, "drifted_high": 0, "drifted_low": 0}
    drifted: List[Tuple[float, str, Dict[str, Any]]] = []

    for row in rows:
        if row.trust_score is None:
            bands["consistent"] += 1
            continue

        score = float(row.trust_score)
        actual_rank = tier_ranks.get(row.risk_tier)
        if actual_rank is None:
            bands["consistent"] += 1
            continue

        score_rank = _score_band(score, percent_scale)
        if score_rank == actual_rank:
            bands["consistent"] += 1
            continue

        if score_rank > actual_rank:
            bands["drifted_high"] += 1
        else:
            bands["drifted_low"] += 1

        sample = {
            "server_id": row.server_id,
            "name": row.name,
            "trust_score": score,
            "risk_tier": row.risk_tier,
            "verdict": row.verdict,
            "last_assessed": row.last_assessed,
        }
        drift = _drift_magnitude(score, actual_rank, percent_scale)
        drifted.append((drift, str(row.server_id or ""), sample))

    drifted.sort(key=lambda item: (-item[0], item[1]))
    sample_limit = max(0, min(int(limit), len(drifted)))
    samples = [item[2] for item in drifted[:sample_limit]]
    return {"bands": bands, "samples": samples}


def trust_score_tier_consistency(
    db: Session,
    limit: int = 200,
) -> Dict[str, Any]:
    """Compatibility name for the consistency computation."""
    return compute_tier_consistency(db, limit)


def get_trust_score_tier_consistency(
    db: Session,
    limit: int = 200,
) -> Dict[str, Any]:
    """Compatibility name for the consistency computation."""
    return compute_tier_consistency(db, limit)


router = APIRouter(prefix="/api/registry")


@router.get("/trust-tier-consistency")
def trust_tier_consistency_route(
    limit: int = Query(default=200, ge=0, le=1000),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return compute_tier_consistency(db, limit)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="consistent-low",
                    name="Consistent Low",
                    trust_score=0.20,
                    risk_tier="LOW",
                    verdict="trusted",
                    last_assessed=None,
                ),
                McpServerRegistry(
                    server_id="consistent-high",
                    name="Consistent High",
                    trust_score=0.80,
                    risk_tier="HIGH",
                    verdict="review",
                    last_assessed=None,
                ),
                McpServerRegistry(
                    server_id="known-drifted-high",
                    name="Known Drifted High",
                    trust_score=0.90,
                    risk_tier="LOW",
                    verdict="drifted",
                    last_assessed=None,
                ),
                McpServerRegistry(
                    server_id="known-drifted-low",
                    name="Known Drifted Low",
                    trust_score=0.10,
                    risk_tier="HIGH",
                    verdict="drifted",
                    last_assessed=None,
                ),
            ]
        )
        session.commit()

    def override_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_session

    with TestClient(test_app) as client:
        response = client.get(
            "/api/registry/trust-tier-consistency",
            params={"limit": 200},
        )
        assert response.status_code == 200
        payload = response.json()
        assert sum(payload["bands"].values()) == 4
        assert payload["bands"]["consistent"] == 2
        assert payload["bands"]["drifted_high"] == 1
        assert payload["bands"]["drifted_low"] == 1
        assert any(
            row["server_id"] == "known-drifted-high"
            for row in payload["samples"]
        )
        assert any(
            row["server_id"] == "known-drifted-low"
            for row in payload["samples"]
        )

    print("PASS")