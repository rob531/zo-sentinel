"""logic.py -- risk-tier distribution and registry-source cross-tab."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


UNASSESSED_TIER = "Unassayed"
UNASSESSED_NOTE = "Unassayed: not enough evidence yet"


def risk_tier_mix(db: Session) -> Dict[str, Any]:
    """Return the risk-tier distribution and tier/source cross-tab."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.risk_tier,
            McpServerRegistry.registry_source,
        )
    ).all()

    total = len(rows)
    tier_counts: Counter[str] = Counter()
    tier_samples: Dict[str, List[str]] = defaultdict(list)
    source_counts: Dict[str, Counter[str]] = defaultdict(Counter)
    null_value_count = 0
    unknown_value_count = 0

    for server_id, risk_tier, registry_source in rows:
        tier = risk_tier.strip() if isinstance(risk_tier, str) else risk_tier
        source = registry_source.strip() if isinstance(registry_source, str) else registry_source

        if tier is None or tier == "":
            null_value_count += 1
            effective_tier = UNASSESSED_TIER
        elif isinstance(tier, str) and tier.upper() == "UNKNOWN":
            unknown_value_count += 1
            effective_tier = UNASSESSED_TIER
        else:
            effective_tier = tier

        tier_counts[effective_tier] += 1
        if len(tier_samples[effective_tier]) < 5:
            tier_samples[effective_tier].append(server_id)
        source_counts[effective_tier][source or "unknown"] += 1

    buckets = []
    for tier in sorted(tier_counts):
        count = tier_counts[tier]
        buckets.append(
            {
                "tier": tier,
                "count": count,
                "pct": round((count / total) * 100, 2) if total else 0.0,
                "sample_server_ids": tier_samples[tier],
                **(
                    {"reason": UNASSESSED_NOTE}
                    if tier == UNASSESSED_TIER
                    else {}
                ),
            }
        )

    cross_tab = []
    for tier in sorted(source_counts):
        for source in sorted(source_counts[tier]):
            cross_tab.append(
                {
                    "tier": tier,
                    "registry_source": source,
                    "count": source_counts[tier][source],
                }
            )

    cross_tab_by_tier = {
        tier: dict(source_counts[tier]) for tier in sorted(source_counts)
    }

    return {
        "buckets": buckets,
        "total": total,
        "null_count": null_value_count + unknown_value_count,
        "null_value_count": null_value_count,
        "unknown_value_count": unknown_value_count,
        "unassessed_note": UNASSESSED_NOTE,
        "cross_tab": cross_tab,
        "cross_tab_by_tier": cross_tab_by_tier,
    }


def get_risk_tier_mix(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers that use a get_* data-layer convention."""
    return risk_tier_mix(db)


def build_risk_tier_mix(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers that use a build_* data-layer convention."""
    return risk_tier_mix(db)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()

    @test_app.get("/api/risk-tier/mix")
    def risk_tier_mix_endpoint(db: Session = Depends(get_session)):
        return risk_tier_mix(db)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSessionLocal = sessionmaker(bind=engine)
    test_db = TestingSessionLocal()

    try:
        test_db.add_all(
            [
                McpServerRegistry(
                    server_id="server-critical-1",
                    name="Critical One",
                    risk_tier="CRITICAL",
                    registry_source="github",
                ),
                McpServerRegistry(
                    server_id="server-critical-2",
                    name="Critical Two",
                    risk_tier="CRITICAL",
                    registry_source="github",
                ),
                McpServerRegistry(
                    server_id="server-low-1",
                    name="Low One",
                    risk_tier="LOW",
                    registry_source="npm",
                ),
                McpServerRegistry(
                    server_id="server-low-2",
                    name="Low Two",
                    risk_tier="LOW",
                    registry_source="npm",
                ),
                McpServerRegistry(
                    server_id="server-unassessed",
                    name="Unassessed Server",
                    risk_tier=None,
                    registry_source="github",
                ),
            ]
        )
        test_db.commit()

        test_app.dependency_overrides[get_session] = lambda: test_db
        response = TestClient(test_app).get("/api/risk-tier/mix")
        assert response.status_code == 200
        payload = response.json()
        critical = next(
            bucket for bucket in payload["buckets"] if bucket["tier"] == "CRITICAL"
        )
        assert critical["count"] == 2
        assert payload["null_count"] == 1
        assert payload["unassessed_note"] == UNASSESSED_NOTE
        print("PASS")
    finally:
        test_db.close()
        engine.dispose()