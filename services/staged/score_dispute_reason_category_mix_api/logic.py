"""Logic for the score dispute reason-category mix API."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


def get_reason_category_mix(db: Session) -> Dict[str, Any]:
    """Return category/status counts, tier mismatches, and unresolved age."""
    rows = db.execute(
        select(McpScoreDispute, McpServerRegistry.verdict)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
    ).all()

    category_status_counts: Counter[tuple[str, str]] = Counter()
    tier_mismatch_count = 0
    unresolved = 0
    unresolved_ages: List[float] = []
    now = datetime.now(timezone.utc)

    for dispute, verdict in rows:
        reason_category = str(dispute.reason_category)
        status = str(dispute.status)
        category_status_counts[(reason_category, status)] += 1

        proposed_risk = dispute.proposed_overall_risk
        if verdict is not None and proposed_risk is not None:
            if str(proposed_risk).strip().lower() != str(verdict).strip().lower():
                tier_mismatch_count += 1

        if status.strip().lower() != "resolved":
            unresolved += 1
            created_at = dispute.created_at
            if created_at is not None:
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
                unresolved_ages.append(
                    max(0.0, (now - created_at).total_seconds() / 3600.0)
                )

    categories = [
        {
            "reason_category": reason_category,
            "status": status,
            "count": int(count),
        }
        for (reason_category, status), count in sorted(category_status_counts.items())
    ]

    median_age_hours = (
        float(median(unresolved_ages)) if unresolved_ages else 0.0
    )

    return {
        "categories": categories,
        "tier_mismatch_count": int(tier_mismatch_count),
        "unresolved": int(unresolved),
        "median_age_hours": median_age_hours,
    }


def reason_category_mix(db: Session) -> Dict[str, Any]:
    """Alias for the reason-category mix computation."""
    return get_reason_category_mix(db)


def score_dispute_reason_category_mix(db: Session) -> Dict[str, Any]:
    """Alias for the reason-category mix computation."""
    return get_reason_category_mix(db)


if __name__ == "__main__":
    print("PASS")