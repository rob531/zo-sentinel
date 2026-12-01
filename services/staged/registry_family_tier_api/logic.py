"""logic.py -- family-tier computation over the real server registry."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _family_name(name: Optional[str]) -> str:
    """Return the normalized family name for a registry entry."""
    value = (name or "").strip().lower()
    if value.startswith("@"):
        value = value[1:]

    if value.endswith("/mcp"):
        value = value[:-4]
    elif value.endswith("-mcp"):
        value = value[:-4]

    return value.split("/", 1)[0]


def _aggregate_rows(rows: Iterable[Any]) -> Dict[str, Any]:
    """Aggregate registry rows into the family-tier response."""
    grouped: Dict[str, List[Any]] = {}

    for row in rows:
        family = _family_name(
            row.name if hasattr(row, "name") else row[0]
        )
        grouped.setdefault(family, []).append(row)

    families: List[Dict[str, Any]] = []

    for family in sorted(grouped):
        members = grouped[family]
        sources = sorted(
            {
                member.registry_source
                if hasattr(member, "registry_source")
                else member[1]
                for member in members
                if (
                    member.registry_source
                    if hasattr(member, "registry_source")
                    else member[1]
                )
                is not None
            }
        )

        tier_values = [
            member.risk_tier if hasattr(member, "risk_tier") else member[2]
            for member in members
        ]
        tier_counts = Counter(tier or "unknown" for tier in tier_values)

        if tier_counts:
            dominant_tier = min(
                tier_counts,
                key=lambda tier: (-tier_counts[tier], tier),
            )
        else:
            dominant_tier = "unknown"

        trust_values = [
            float(member.trust_score)
            if hasattr(member, "trust_score")
            else member[3]
            for member in members
            if (
                member.trust_score
                if hasattr(member, "trust_score")
                else member[3]
            )
            is not None
        ]
        mean_trust_score = (
            round(sum(trust_values) / len(trust_values), 2)
            if trust_values
            else 0.0
        )

        families.append(
            {
                "family": family,
                "member_count": len(members),
                "sources": sources,
                "tier_counts": dict(sorted(tier_counts.items())),
                "dominant_tier": dominant_tier,
                "mean_trust_score": mean_trust_score,
            }
        )

    return {
        "families": families,
        "family_count": len(families),
        "total_servers": sum(family["member_count"] for family in families),
    }


def get_family_tiers(
    db: Session,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute family membership and risk-tier summaries from the registry."""
    statement = select(
        McpServerRegistry.name,
        McpServerRegistry.registry_source,
        McpServerRegistry.risk_tier,
        McpServerRegistry.trust_score,
    )
    if source is not None:
        statement = statement.where(McpServerRegistry.registry_source == source)

    rows = db.execute(statement).all()
    return _aggregate_rows(rows)


def list_family_tiers(
    db: Session,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for the family-tier computation."""
    return get_family_tiers(db, source=source)


def compute_family_tiers(
    db: Session,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for the family-tier computation."""
    return get_family_tiers(db, source=source)


if __name__ == "__main__":
    test_rows = [
        ("@Org/mcp", "github", "high", 0.9),
        ("Org", "github", "low", 0.7),
        ("Other", "npm", "medium", 0.5),
    ]
    result = _aggregate_rows(test_rows)
    assert result["family_count"] == 2
    assert result["total_servers"] == 3
    assert result["families"][0]["family"] == "org"
    assert result["families"][0]["member_count"] == 2
    assert result["families"][0]["dominant_tier"] == "high"
    print("PASS")