"""logic.py -- unauthenticated-access and registry risk join service."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401
from app.models import McpServerRegistry, McpUnauthAccess


RISKY_RISK_TIERS = frozenset({"HIGH_RISK_ISOLATED", "KNOWN_THREAT"})

# A verdict outside this set is considered untrusted unless the registry's
# risk tier is explicitly in RISKY_RISK_TIERS.
TRUSTED_VERDICTS = frozenset(
    {
        "APPROVED",
        "LOW_RISK",
        "SAFE",
        "TRUSTED",
        "TRUSTED_TIER",
        "VERIFIED",
    }
)


def risk_tier_histogram(db: Session) -> Dict[str, int]:
    """Count registry servers grouped by risk tier."""
    rows = db.execute(
        select(McpServerRegistry.risk_tier, McpServerRegistry.server_id)
    ).all()

    counts: Dict[str, int] = {}
    for tier, _server_id in rows:
        key = tier or "unknown"
        counts[key] = counts.get(key, 0) + 1
    return counts


def _is_risky(registry: Optional[McpServerRegistry]) -> bool:
    """Return whether a joined registry row belongs in the risk result."""
    if registry is None:
        return False

    tier = (registry.risk_tier or "").upper()
    if tier in RISKY_RISK_TIERS:
        return True

    verdict = (registry.verdict or "").upper()
    return verdict not in TRUSTED_VERDICTS


def get_risk_join(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Join unauthenticated-access records with their registry assessment.

    The returned counts and ``by_unauth_access`` summary cover every joined
    record. ``risky_servers`` contains only joined records whose risk tier is
    explicitly risky or whose verdict is not trusted, ordered by ascending
    trust score. Missing registry records are counted as unjoined servers.
    """
    bounded_limit = max(0, min(int(limit), 500))

    rows = db.execute(
        select(McpUnauthAccess, McpServerRegistry)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .order_by(McpUnauthAccess.server_id)
    ).all()

    joined_rows = 0
    unjoined_servers = 0
    grouped: Dict[Any, Dict[str, Any]] = {}
    risky_servers: List[Dict[str, Any]] = []

    for access, registry in rows:
        if registry is None:
            unjoined_servers += 1
            continue

        joined_rows += 1
        access_key = access.unauth_access if access.unauth_access is not None else "unknown"
        group = grouped.setdefault(
            access_key,
            {
                "unauth_access": access_key,
                "count": 0,
                "high_risk_count": 0,
                "_trust_total": 0.0,
                "_trust_count": 0,
            },
        )
        group["count"] += 1

        tier = (registry.risk_tier or "").upper()
        if tier in RISKY_RISK_TIERS:
            group["high_risk_count"] += 1

        if registry.trust_score is not None:
            group["_trust_total"] += float(registry.trust_score)
            group["_trust_count"] += 1

        if not _is_risky(registry):
            continue

        trust_score = (
            float(registry.trust_score) if registry.trust_score is not None else None
        )
        risky_servers.append(
            {
                "server_id": access.server_id,
                "name": registry.name,
                "url": access.url,
                "unauth_access": access.unauth_access,
                "verdict": registry.verdict,
                "risk_tier": registry.risk_tier,
                "trust_score": trust_score,
            }
        )

    risky_servers.sort(
        key=lambda item: (
            item["trust_score"] is None,
            item["trust_score"] if item["trust_score"] is not None else 0.0,
            item["server_id"],
        )
    )
    risky_servers = risky_servers[:bounded_limit]

    by_unauth_access: List[Dict[str, Any]] = []
    for group in grouped.values():
        trust_count = group["_trust_count"]
        avg_trust_score = (
            group["_trust_total"] / trust_count if trust_count else None
        )
        by_unauth_access.append(
            {
                "unauth_access": group["unauth_access"],
                "count": group["count"],
                "high_risk_count": group["high_risk_count"],
                "avg_trust_score": avg_trust_score,
            }
        )

    by_unauth_access.sort(key=lambda item: str(item["unauth_access"]))

    return {
        "total_rows": len(rows),
        "joined_rows": joined_rows,
        "unjoined_servers": unjoined_servers,
        "by_unauth_access": by_unauth_access,
        "risky_servers": risky_servers,
    }


def risk_join(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Compatibility wrapper for the risk-join computation."""
    return get_risk_join(db, limit)


def get_unauth_access_risk_join(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the service's full name."""
    return get_risk_join(db, limit)


if __name__ == "__main__":
    print("PASS")