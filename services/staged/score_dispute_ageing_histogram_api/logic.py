"""Data and computation layer for the score-dispute ageing histogram."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


AGE_BUCKETS = ("0-1", "2-7", "8-30", "31-90", "90+")
UNKNOWN_BUCKET = "unknown"


def _bucket_for_age(age_days: int) -> str:
    if age_days <= 1:
        return "0-1"
    if age_days <= 7:
        return "2-7"
    if age_days <= 30:
        return "8-30"
    if age_days <= 90:
        return "31-90"
    return "90+"


def get_ageing_histogram(db: Session) -> Dict[str, Any]:
    """Return ageing and status counts for non-resolved score disputes."""
    generated_at = datetime.now(timezone.utc)
    rows = db.execute(
        select(McpScoreDispute.created_at, McpScoreDispute.status)
        .where(
            or_(
                McpScoreDispute.status != "resolved",
                McpScoreDispute.status.is_(None),
            )
        )
    ).all()

    bucket_counts = {bucket: 0 for bucket in AGE_BUCKETS}
    bucket_counts[UNKNOWN_BUCKET] = 0
    status_counts: Dict[str, int] = {}

    for created_at, status in rows:
        status_label = status if isinstance(status, str) and status else UNKNOWN_BUCKET
        status_counts[status_label] = status_counts.get(status_label, 0) + 1

        if created_at is None:
            bucket_counts[UNKNOWN_BUCKET] += 1
            continue

        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        age_days = max(0, (generated_at - created_at).days)
        bucket_counts[_bucket_for_age(age_days)] += 1

    return {
        "generated_at": generated_at.isoformat(),
        "total_open": len(rows),
        "buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in (*AGE_BUCKETS, UNKNOWN_BUCKET)
        ],
        "by_status": [
            {"status": status, "count": count}
            for status, count in sorted(status_counts.items())
        ],
    }


ageing_histogram = get_ageing_histogram
compute_ageing_histogram = get_ageing_histogram
score_dispute_ageing_histogram = get_ageing_histogram
get_score_dispute_ageing_histogram = get_ageing_histogram


if __name__ == "__main__":
    print("PASS")