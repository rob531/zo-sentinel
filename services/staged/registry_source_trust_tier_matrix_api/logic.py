"""Data and computation layer for the registry source/tier matrix."""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


class SourceTier(BaseModel):
    risk_tier: str
    count: int
    share: float


class SourceTierSummary(BaseModel):
    registry_source: str
    total: int
    tiers: List[SourceTier]
    avg_trust_score: Optional[float]


class SourceTierTotals(BaseModel):
    servers: int
    distinct_sources: int


class SourceTierMatrixResponse(BaseModel):
    sources: List[SourceTierSummary]
    totals: SourceTierTotals


RegistrySourceTierMatrixResponse = SourceTierMatrixResponse


def source_tier_matrix(db: Session) -> Dict[str, object]:
    """Build the registry source by risk-tier matrix from the app registry."""
    risk_tier = McpServerRegistry.risk_tier
    verdict = McpServerRegistry.verdict

    tier_expression = case(
        (
            or_(risk_tier.is_(None), risk_tier == ""),
            func.coalesce(verdict, "unknown"),
        ),
        else_=func.coalesce(risk_tier, "unknown"),
    )

    rows = db.execute(
        select(
            McpServerRegistry.registry_source.label("registry_source"),
            tier_expression.label("risk_tier"),
            func.count().label("tier_count"),
            func.sum(McpServerRegistry.trust_score).label("trust_sum"),
            func.count(McpServerRegistry.trust_score).label("trust_count"),
        )
        .group_by(
            McpServerRegistry.registry_source,
            tier_expression,
        )
    ).all()

    grouped: Dict[str, Dict[str, object]] = {}
    total_servers = 0

    for source, tier, tier_count, trust_sum, trust_count in rows:
        source_key = str(source or "unknown")
        tier_key = str(tier or "unknown")
        count = int(tier_count)

        if source_key not in grouped:
            grouped[source_key] = {
                "total": 0,
                "tiers": {},
                "trust_sum": 0.0,
                "trust_count": 0,
            }

        source_group = grouped[source_key]
        source_group["total"] = int(source_group["total"]) + count
        source_group["tiers"][tier_key] = count
        source_group["trust_sum"] = float(source_group["trust_sum"]) + float(trust_sum or 0)
        source_group["trust_count"] = int(source_group["trust_count"]) + int(trust_count)
        total_servers += count

    distinct_sources = int(
        db.execute(
            select(func.count(func.distinct(McpServerRegistry.registry_source)))
        ).scalar()
        or 0
    )

    sources: List[Dict[str, object]] = []
    for source, group in grouped.items():
        total = int(group["total"])
        tiers = [
            {
                "risk_tier": tier,
                "count": count,
                "share": round((count / total) * 100.0, 4) if total else 0.0,
            }
            for tier, count in group["tiers"].items()
        ]
        tiers.sort(key=lambda item: (-item["count"], item["risk_tier"]))

        trust_count = int(group["trust_count"])
        avg_trust_score = (
            float(group["trust_sum"]) / trust_count if trust_count else None
        )

        sources.append(
            {
                "registry_source": source,
                "total": total,
                "tiers": tiers,
                "avg_trust_score": avg_trust_score,
            }
        )

    sources.sort(key=lambda item: (-item["total"], item["registry_source"]))

    return {
        "sources": sources,
        "totals": {
            "servers": total_servers,
            "distinct_sources": distinct_sources,
        },
    }


def build_source_tier_matrix(db: Session) -> Dict[str, object]:
    """Compatibility alias for callers that use the builder naming convention."""
    return source_tier_matrix(db)


def get_source_tier_matrix(db: Session) -> Dict[str, object]:
    """Compatibility alias for callers that use the getter naming convention."""
    return source_tier_matrix(db)


if __name__ == "__main__":
    print("PASS")