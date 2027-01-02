"""Data and computation layer for registry verdict/risk-tier consistency."""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


VERDICT_TO_RISK_TIER: Dict[str, str] = {
    "TRUSTED_GENERAL": "LOW",
    "TRUSTED_RESEARCH": "LOW",
    "ENTERPRISE_CONTROLLED": "MEDIUM",
    "CAUTION_LIMITED": "MEDIUM",
    "HIGH_RISK_ISOLATED": "HIGH",
    "KNOWN_THREAT": "HIGH",
    "INSUFFICIENT": "UNKNOWN",
}


def _present(value: Optional[str]) -> bool:
    return value is not None and bool(value.strip())


def classify_verdict_tier(
    verdict: Optional[str], risk_tier: Optional[str]
) -> str:
    """Return ``consistent``, ``inconsistent``, or ``unset`` for a row."""
    if not _present(verdict) or not _present(risk_tier):
        return "unset"
    expected_tier = VERDICT_TO_RISK_TIER.get(verdict.strip())
    return "consistent" if expected_tier == risk_tier.strip() else "inconsistent"


def verdict_tier_consistency(db: Session) -> Dict[str, object]:
    """Compute registry verdict/risk-tier consistency from the real ORM model."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
        )
    ).all()

    total = len(rows)
    labelled = 0
    consistent = 0
    inconsistent = 0
    unset = 0
    source_counts: Dict[str, Dict[str, int]] = {}
    classified_samples: List[Dict[str, object]] = []

    for server_id, name, registry_source, verdict, risk_tier in rows:
        source = (registry_source or "").strip() or "unknown"
        source_counts.setdefault(source, {"total": 0, "inconsistent": 0})
        source_counts[source]["total"] += 1

        classification = classify_verdict_tier(verdict, risk_tier)
        if classification == "unset":
            unset += 1
            continue

        labelled += 1
        is_consistent = classification == "consistent"
        if is_consistent:
            consistent += 1
        else:
            inconsistent += 1
            source_counts[source]["inconsistent"] += 1

        classified_samples.append(
            {
                "server_id": str(server_id),
                "name": name,
                "verdict": verdict,
                "risk_tier": risk_tier,
                "consistent": is_consistent,
            }
        )

    consistency_pct = round((consistent / labelled) * 100.0, 2) if labelled else 0.0
    classified_samples.sort(key=lambda sample: sample["server_id"])

    return {
        "total": total,
        "labelled": labelled,
        "consistent": consistent,
        "inconsistent": inconsistent,
        "unset": unset,
        "consistency_pct": consistency_pct,
        "by_registry_source": [
            {
                "registry_source": source,
                "total": counts["total"],
                "inconsistent": counts["inconsistent"],
            }
            for source, counts in sorted(source_counts.items())
        ],
        "samples": classified_samples[:50],
    }


compute_verdict_tier_consistency = verdict_tier_consistency
compute_consistency = verdict_tier_consistency
get_consistency_data = verdict_tier_consistency
get_consistency_report = verdict_tier_consistency
build_report = verdict_tier_consistency


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="trusted-low",
                    name="Trusted Low",
                    registry_source="test",
                    verdict="TRUSTED_GENERAL",
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="threat-high",
                    name="Threat High",
                    registry_source="test",
                    verdict="HIGH_RISK_ISOLATED",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="trusted-high",
                    name="Trusted High",
                    registry_source="test",
                    verdict="TRUSTED_GENERAL",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="unset-tier",
                    name="Unset Tier",
                    registry_source="test",
                    verdict="TRUSTED_RESEARCH",
                    risk_tier=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/registry/verdict-tier-consistency")
    def registry_verdict_tier_consistency_endpoint(
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return verdict_tier_consistency(db)

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/verdict-tier-consistency")
        assert response.status_code == 200
        payload = response.json()

    assert payload["inconsistent"] == 1
    assert payload["unset"] == 1
    assert payload["labelled"] == 3
    assert abs(payload["consistency_pct"] - 66.67) <= 0.01
    print("PASS")


if __name__ == "__main__":
    _self_test()