"""logic.py -- registry trust/verdict cross-tabulation computation layer.

Reads the authoritative application registry through the app.db SQLAlchemy
session and app.models ORM model. No writes, network calls, or inline data
stores are used by the service implementation.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _bucket(trust_score: float) -> str:
    """Return the trust-score band for a non-null score."""
    if trust_score < 20:
        return "0-20"
    if trust_score < 40:
        return "20-40"
    if trust_score < 60:
        return "40-60"
    if trust_score < 80:
        return "60-80"
    return "80-100"


def get_registry_trust_verdict_crosstab(db: Session) -> Dict[str, Any]:
    """Compute trust-score, verdict, risk-tier, and registry-source aggregates."""
    rows = db.execute(
        select(
            McpServerRegistry.trust_score,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            McpServerRegistry.confidence,
            McpServerRegistry.registry_source,
        )
    ).all()

    totals = {
        "servers": len(rows),
        "with_trust_score": sum(
            1 for row in rows if row.trust_score is not None
        ),
        "missing_trust_score": sum(
            1 for row in rows if row.trust_score is None
        ),
        "distinct_verdicts": len(
            {row.verdict for row in rows if row.verdict is not None}
        ),
    }

    crosstab_counts: Dict[tuple[str, str], int] = {}
    for row in rows:
        if row.trust_score is None:
            continue
        band = _bucket(float(row.trust_score))
        verdict = row.verdict or "unknown"
        key = (band, verdict)
        crosstab_counts[key] = crosstab_counts.get(key, 0) + 1

    crosstab: List[Dict[str, Any]] = [
        {"band": band, "verdict": verdict, "count": count}
        for (band, verdict), count in sorted(crosstab_counts.items())
    ]

    risk_tiers: Dict[str, List[Any]] = {}
    for row in rows:
        tier = row.risk_tier or "unknown"
        risk_tiers.setdefault(tier, []).append(row)

    by_risk_tier: List[Dict[str, Any]] = []
    for tier, tier_rows in sorted(risk_tiers.items()):
        trust_scores = [
            float(row.trust_score)
            for row in tier_rows
            if row.trust_score is not None
        ]
        confidences = [
            float(row.confidence)
            for row in tier_rows
            if row.confidence is not None
        ]
        by_risk_tier.append(
            {
                "risk_tier": tier,
                "count": len(tier_rows),
                "mean_trust_score": (
                    sum(trust_scores) / len(trust_scores)
                    if trust_scores
                    else None
                ),
                "mean_confidence": (
                    sum(confidences) / len(confidences)
                    if confidences
                    else None
                ),
                "missing_trust_score": sum(
                    1 for row in tier_rows if row.trust_score is None
                ),
            }
        )

    sources: Dict[str, List[Any]] = {}
    for row in rows:
        source = row.registry_source or "unknown"
        sources.setdefault(source, []).append(row)

    by_source: List[Dict[str, Any]] = []
    for source, source_rows in sorted(sources.items()):
        trust_scores = [
            float(row.trust_score)
            for row in source_rows
            if row.trust_score is not None
        ]
        by_source.append(
            {
                "registry_source": source,
                "count": len(source_rows),
                "mean_trust_score": (
                    sum(trust_scores) / len(trust_scores)
                    if trust_scores
                    else None
                ),
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": totals,
        "crosstab": crosstab,
        "by_risk_tier": by_risk_tier,
        "by_source": by_source,
    }


# Keep the computation name discoverable for routers using the service's
# conventional ``build_*`` naming.
build_registry_trust_verdict_crosstab = get_registry_trust_verdict_crosstab


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_app = FastAPI()
    test_engine = create_engine("sqlite:///:memory:")
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/trust-verdict-crosstab")
    def trust_verdict_crosstab(db: Session = Depends(get_session)):
        return get_registry_trust_verdict_crosstab(db)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="selftest-1",
                    name="Selftest One",
                    registry_source="source-a",
                    trust_score=10,
                    verdict="trusted",
                    confidence=0.8,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="selftest-2",
                    name="Selftest Two",
                    registry_source="source-a",
                    trust_score=25,
                    verdict="review",
                    confidence=0.6,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="selftest-3",
                    name="Selftest Three",
                    registry_source="source-b",
                    trust_score=50,
                    verdict="trusted",
                    confidence=0.9,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="selftest-4",
                    name="Selftest Four",
                    registry_source="source-b",
                    trust_score=90,
                    verdict="review",
                    confidence=0.7,
                    risk_tier="high",
                ),
            ]
        )
        session.commit()

        result = get_registry_trust_verdict_crosstab(session)
        assert result["totals"]["servers"] == 4
        assert sum(row["count"] for row in result["crosstab"]) == 4
        assert result["crosstab"]
        assert result["by_risk_tier"]
        assert all(
            "mean_trust_score" in row for row in result["by_risk_tier"]
        )

    print("PASS")