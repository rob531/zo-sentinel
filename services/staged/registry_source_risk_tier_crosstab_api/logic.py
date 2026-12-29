"""Data and computation layer for the registry source risk-tier crosstab."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


_RISK_TIER_ORDER = (
    "critical",
    "high",
    "medium",
    "low",
    "minimal",
    "safe",
)

_RISK_TIER_RANK = {
    tier: index
    for index, tier in enumerate(reversed(_RISK_TIER_ORDER))
}

_PROBABILITY_BANDS = (
    (0.80, "critical"),
    (0.60, "high"),
    (0.40, "medium"),
    (0.20, "low"),
    (0.05, "minimal"),
    (0.00, "safe"),
)


def _normalized(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def _closest_known_tier(tier: str, known_tiers: Iterable[str]) -> Optional[str]:
    known = list(known_tiers)
    if not known:
        return None
    if tier in known:
        return tier
    target_rank = _RISK_TIER_RANK.get(tier)
    if target_rank is None:
        return None
    return min(
        known,
        key=lambda candidate: (
            abs(_RISK_TIER_RANK.get(candidate, target_rank) - target_rank),
            candidate,
        ),
    )


def _tier_from_probability(
    probability: float,
    known_tiers: Iterable[str],
) -> Optional[str]:
    for threshold, tier in _PROBABILITY_BANDS:
        if probability >= threshold:
            return _closest_known_tier(tier, known_tiers) or tier
    return None


def _derive_tier(
    probability: Optional[float],
    label: Optional[str],
    known_tiers: Iterable[str],
) -> Optional[str]:
    normalized_label = _normalized(label)
    known = set(known_tiers)

    if normalized_label and (not known or normalized_label in known):
        return normalized_label

    if probability is None:
        return None

    probability = max(0.0, min(1.0, float(probability)))
    derived = _tier_from_probability(probability, known)
    if derived:
        return derived

    if normalized_label:
        return normalized_label
    return None


def crosstab_source_risk_tier(
    db: Session,
    min_servers: int = 1,
) -> Dict[str, Any]:
    """Cross-tabulate registry servers by source and resolved risk tier."""
    if min_servers < 1:
        raise ValueError("min_servers must be at least 1")

    registry_rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
        )
    ).all()

    known_tiers = {
        normalized
        for row in registry_rows
        if (normalized := _normalized(row.risk_tier)) is not None
    }
    servers_needing_derivation = [
        row.server_id
        for row in registry_rows
        if _normalized(row.risk_tier) is None
    ]

    axis_scores: Dict[Any, Any] = {}
    if servers_needing_derivation:
        score_rows = db.execute(
            select(
                McpLlmAxisScore.server_id,
                McpLlmAxisScore.p_top,
                McpLlmAxisScore.label,
            )
            .where(
                McpLlmAxisScore.axis_name == "overall_risk",
                McpLlmAxisScore.server_id.in_(servers_needing_derivation),
            )
            .order_by(
                McpLlmAxisScore.scored_at.desc().nulls_last(),
                McpLlmAxisScore.id.desc(),
            )
        ).all()
        for score in score_rows:
            axis_scores.setdefault(score.server_id, score)

    counts: Dict[str, Counter[str]] = defaultdict(Counter)
    unclassified_sources = 0

    for row in registry_rows:
        source = _normalized(row.registry_source)
        if source is None:
            unclassified_sources += 1
            continue

        tier = _normalized(row.risk_tier)
        if tier is None:
            score = axis_scores.get(row.server_id)
            if score is not None:
                tier = _derive_tier(score.p_top, score.label, known_tiers)

        counts[source][tier or "unclassified"] += 1

    sources: List[Dict[str, Any]] = []
    for source, tier_counts in counts.items():
        server_count = sum(tier_counts.values())
        if server_count < min_servers:
            continue

        tiers = [
            {
                "risk_tier": tier,
                "count": int(count),
                "share": round(int(count) / server_count, 4),
            }
            for tier, count in sorted(
                tier_counts.items(),
                key=lambda item: (-int(item[1]), item[0]),
            )
        ]
        sources.append(
            {
                "registry_source": source,
                "server_count": int(server_count),
                "tiers": tiers,
            }
        )

    sources.sort(key=lambda item: (-item["server_count"], item["registry_source"]))
    return {
        "sources": sources,
        "unclassified_sources": int(unclassified_sources),
    }


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    test_session_factory = sessionmaker(
        bind=test_engine,
        autoflush=False,
        expire_on_commit=False,
    )

    with test_session_factory() as test_db:
        test_db.add_all(
            [
                McpServerRegistry(
                    server_id="crosstab-test-1",
                    registry_source="source-a",
                    risk_tier="safe",
                ),
                McpServerRegistry(
                    server_id="crosstab-test-2",
                    registry_source="source-a",
                    risk_tier="safe",
                ),
                McpServerRegistry(
                    server_id="crosstab-test-3",
                    registry_source="source-b",
                    risk_tier="critical",
                ),
                McpServerRegistry(
                    server_id="crosstab-test-4",
                    registry_source="source-b",
                    risk_tier="critical",
                ),
            ]
        )
        test_db.commit()

        test_app = FastAPI()

        @test_app.get("/api/registry/source-risk-tier-crosstab")
        def test_endpoint(
            min_servers: int = Query(1, ge=1),
            db: Session = Depends(get_session),
        ) -> Dict[str, Any]:
            return crosstab_source_risk_tier(db, min_servers)

        def override_get_session() -> Session:
            return test_db

        test_app.dependency_overrides[get_session] = override_get_session

        response = TestClient(test_app).get(
            "/api/registry/source-risk-tier-crosstab"
        )
        assert response.status_code == 200
        payload = response.json()
        assert sum(item["server_count"] for item in payload["sources"]) == 4
        assert any(
            item["registry_source"] == "source-a"
            and {tier["risk_tier"]: tier["count"] for tier in item["tiers"]}
            == {"safe": 2}
            and sum(tier["share"] for tier in item["tiers"]) == 1.0
            for item in payload["sources"]
        )

    print("PASS")