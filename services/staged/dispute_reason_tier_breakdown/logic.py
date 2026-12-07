"""Data and computation layer for dispute reason and risk-tier breakdowns."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpScoreDispute, McpServerRegistry


_OPEN_STATUSES = {"open", "submitted"}


def _age_days(created_at: datetime, now: datetime) -> float:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return max(0.0, (now - created_at).total_seconds() / 86400.0)


def reason_tier_breakdown(db: Session) -> Dict[str, Any]:
    """Return dispute counts by reason category and current server risk tier."""
    rows = db.execute(
        select(
            McpScoreDispute.reason_category,
            McpScoreDispute.status,
            McpScoreDispute.proposed_overall_risk,
            McpScoreDispute.created_at,
            McpServerRegistry.risk_tier,
        ).join(
            McpServerRegistry,
            McpScoreDispute.server_id == McpServerRegistry.server_id,
        )
    ).all()

    now = datetime.now(timezone.utc)
    reason_counts: Dict[str, Dict[str, int]] = {}
    tier_counts: Dict[str, int] = {}
    tier_age_totals: Dict[str, float] = {}

    for reason_category, status, _proposed_risk, created_at, risk_tier in rows:
        category = reason_category or "unknown"
        tier = risk_tier or "unknown"
        normalized_status = (status or "").lower()

        category_counts = reason_counts.setdefault(
            category,
            {"count": 0, "open_count": 0, "resolved_count": 0},
        )
        category_counts["count"] += 1
        if normalized_status in _OPEN_STATUSES:
            category_counts["open_count"] += 1
        if normalized_status == "resolved":
            category_counts["resolved_count"] += 1

        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        if created_at is not None:
            tier_age_totals[tier] = tier_age_totals.get(tier, 0.0) + _age_days(
                created_at, now
            )

    by_reason: List[Dict[str, Any]] = [
        {
            "reason_category": category,
            "count": counts["count"],
            "open_count": counts["open_count"],
            "resolved_count": counts["resolved_count"],
        }
        for category, counts in reason_counts.items()
    ]
    by_reason.sort(key=lambda item: (-item["count"], item["reason_category"]))

    by_tier: List[Dict[str, Any]] = []
    for tier, count in tier_counts.items():
        age_total = tier_age_totals.get(tier, 0.0)
        by_tier.append(
            {
                "risk_tier": tier,
                "count": count,
                "avg_age_days": round(age_total / count, 2),
            }
        )
    by_tier.sort(key=lambda item: (-item["count"], item["risk_tier"]))

    return {
        "total": len(rows),
        "by_reason": by_reason,
        "by_tier": by_tier,
        "top_categories": [item["reason_category"] for item in by_reason],
    }


get_reason_tier_breakdown = reason_tier_breakdown
get_dispute_reason_tier_breakdown = reason_tier_breakdown
compute_reason_tier_breakdown = reason_tier_breakdown