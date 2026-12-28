"""logic.py -- trust-score band computation over the real app data layer."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


_BANDS = (
    ("0-20", 0.0, 20.0),
    ("20-40", 20.0, 40.0),
    ("40-60", 40.0, 60.0),
    ("60-80", 60.0, 80.0),
    ("80-100", 80.0, 100.0),
)


def _band_for(score: float) -> str | None:
    if score < 0 or score > 100:
        return None
    for index, (label, lower, upper) in enumerate(_BANDS):
        if lower <= score < upper or (index == len(_BANDS) - 1 and score == upper):
            return label
    return None


def compute_trust_score_bands(db: Session) -> Dict[str, object]:
    """Build the trust-score band profile from the authoritative registry."""
    registry_rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.trust_score,
            McpServerRegistry.risk_tier,
            McpServerRegistry.verdict,
            McpServerRegistry.registry_source,
        )
    ).all()

    # Read the overall-risk axis as part of the registry's authoritative
    # assessment context. Band membership itself is based on trust_score.
    db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.p_top,
            McpLlmAxisScore.scored_at,
        )
        .where(McpLlmAxisScore.axis_name == "overall_risk")
        .order_by(McpLlmAxisScore.scored_at.desc())
    ).all()

    counts = {label: 0 for label, _, _ in _BANDS}
    score_totals = {label: 0.0 for label, _, _ in _BANDS}
    tiers: Dict[str, Dict[str, int]] = {
        label: {} for label, _, _ in _BANDS
    }
    unassayed = 0

    for row in registry_rows:
        score = row.trust_score
        if score is None:
            unassayed += 1
            continue

        numeric_score = float(score)
        label = _band_for(numeric_score)
        if label is None:
            continue

        counts[label] += 1
        score_totals[label] += numeric_score
        tier = row.risk_tier or "unknown"
        tiers[label][tier] = tiers[label].get(tier, 0) + 1

    bands: List[Dict[str, object]] = []
    for label, _, _ in _BANDS:
        count = counts[label]
        if count == 0:
            continue
        bands.append(
            {
                "band": label,
                "count": count,
                "mean_trust": score_totals[label] / count,
                "tiers": tiers[label],
            }
        )

    return {
        "bands": bands,
        "total": len(registry_rows),
        "unassayed": unassayed,
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }


def get_trust_score_bands(db: Session) -> Dict[str, object]:
    """Compatibility alias for the router's data-computation entry point."""
    return compute_trust_score_bands(db)


def build_trust_score_band_profile(db: Session) -> Dict[str, object]:
    """Compatibility alias for callers using the profile terminology."""
    return compute_trust_score_bands(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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
    SessionLocal = sessionmaker(bind=test_engine)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-low",
                    trust_score=10,
                    risk_tier="low",
                    verdict="approved",
                    registry_source="self-test",
                ),
                McpServerRegistry(
                    server_id="self-test-medium",
                    trust_score=50,
                    risk_tier="medium",
                    verdict="approved",
                    registry_source="self-test",
                ),
                McpServerRegistry(
                    server_id="self-test-high",
                    trust_score=90,
                    risk_tier="low",
                    verdict="approved",
                    registry_source="self-test",
                ),
            ]
        )
        db.commit()

    testing_app = FastAPI()

    @testing_app.get("/api/registry/trust-score-bands")
    def trust_score_bands(db: Session = Depends(get_session)):
        return compute_trust_score_bands(db)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    testing_app.dependency_overrides[get_session] = override_get_session

    with TestClient(testing_app) as client:
        response = client.get("/api/registry/trust-score-bands")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["bands"]) == 3
        assert next(
            band for band in payload["bands"] if band["band"] == "40-60"
        )["count"] == 1
        assert payload["unassayed"] == 0

    print("PASS")