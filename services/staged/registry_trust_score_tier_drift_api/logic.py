"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BANDS = ("0-20", "20-40", "40-60", "60-80", "80-100")

_TIER_BANDS = {
    "TRUSTED_GENERAL": "80-100",
    "TRUSTED": "80-100",
    "GENERAL": "80-100",
    "TRUSTED_SPECIALIZED": "60-80",
    "SPECIALIZED": "60-80",
    "LOW_RISK": "60-80",
    "STANDARD": "40-60",
    "STANDARD_RISK": "40-60",
    "MODERATE": "40-60",
    "MODERATE_RISK": "40-60",
    "MEDIUM_RISK": "40-60",
    "ELEVATED": "20-40",
    "ELEVATED_RISK": "20-40",
    "HIGH_RISK": "0-20",
    "HIGH_RISK_ISOLATED": "0-20",
    "CRITICAL": "0-20",
    "CRITICAL_RISK": "0-20",
    "QUARANTINED": "0-20",
    "ISOLATED": "0-20",
}


def _score_band(score: float) -> str:
    if score < 20:
        return "0-20"
    if score < 40:
        return "20-40"
    if score < 60:
        return "40-60"
    if score < 80:
        return "60-80"
    return "80-100"


def _tier_band(tier: Optional[str]) -> Optional[str]:
    if tier is None:
        return None
    return _TIER_BANDS.get(str(tier).strip().upper())


def trust_score_tier_drift(db: Session) -> Dict[str, Any]:
    """Return trust-score/tier disagreements from the real server registry."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.trust_score,
            McpServerRegistry.risk_tier,
        )
    ).all()

    counts = {band: 0 for band in BANDS}
    mismatches: List[Dict[str, Any]] = []

    for server_id, trust_score, risk_tier in rows:
        if trust_score is None:
            continue

        score = float(trust_score)
        score_band = _score_band(score)
        expected_band = _tier_band(risk_tier)

        if expected_band != score_band:
            counts[score_band] += 1
            mismatches.append(
                {
                    "server_id": server_id,
                    "trust_score": trust_score,
                    "risk_tier": risk_tier,
                }
            )

    mismatches.sort(
        key=lambda row: (
            -float(row["trust_score"]),
            str(row["server_id"]),
        )
    )

    return {
        "bands": [
            {
                "band": band,
                "mismatch_count": counts[band],
            }
            for band in BANDS
        ],
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:20],
    }


# Compatibility aliases for callers using the service name as the function name.
registry_trust_score_tier_drift = trust_score_tier_drift
get_trust_score_tier_drift = trust_score_tier_drift


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpServerRegistry(
                server_id="mismatch-high",
                name="Mismatched high score",
                trust_score=90,
                risk_tier="HIGH_RISK_ISOLATED",
                verdict="quarantined",
                last_assessed=datetime.now(timezone.utc),
            ),
            McpServerRegistry(
                server_id="mismatch-low",
                name="Mismatched low score",
                trust_score=10,
                risk_tier="TRUSTED_GENERAL",
                verdict="approved",
                last_assessed=datetime.now(timezone.utc),
            ),
            McpServerRegistry(
                server_id="matching-standard",
                name="Matching standard score",
                trust_score=50,
                risk_tier="STANDARD",
                verdict="approved",
                last_assessed=datetime.now(timezone.utc),
            ),
            McpServerRegistry(
                server_id="matching-specialized",
                name="Matching specialized score",
                trust_score=70,
                risk_tier="TRUSTED_SPECIALIZED",
                verdict="approved",
                last_assessed=datetime.now(timezone.utc),
            ),
        ]
    )
    testing_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/trust-score-tier-drift")
    def trust_score_tier_drift_endpoint(db: Session = Depends(get_session)):
        return trust_score_tier_drift(db)

    def override_session():
        yield testing_session

    that_app.dependency_overrides[get_session] = override_session

    response = TestClient(that_app).get("/api/registry/trust-score-tier-drift")
    assert response.status_code == 200
    payload = response.json()
    assert payload["mismatch_count"] >= 2
    assert any("band" in band for band in payload["bands"])

    print("PASS")