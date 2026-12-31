"""logic.py -- data/computation layer for dispute_reason_category_outcomes_api.

Provides a read‑only aggregation of score dispute reason categories,
their per‑status counts, and median resolution time.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpScoreDispute


def dispute_reason_category_outcomes(
    db: Session, *, status: Optional[str] = None
) -> Dict[str, Any]:
    """Return aggregated dispute reason‑category outcomes.

    Args:
        db: SQLAlchemy session.
        status: Optional status filter; when supplied only rows with this
            exact status are considered.

    Returns:
        Mapping matching the service contract:
        {
            "total": int,
            "by_reason_category": [
                {
                    "reason_category": str,
                    "total": int,
                    "by_status": [{"status": str, "count": int}, ...],
                    "median_resolution_hours": float | None,
                },
                ...
            ],
            "unresolved": int,
        }
    """
    stmt = select(McpScoreDispute)
    if status is not None:
        stmt = stmt.where(McpScoreDispute.status == status)

    rows: List[McpScoreDispute] = db.execute(stmt).scalars().all()

    total = len(rows)

    # Unresolved: rows with a non‑null reason_category whose status is not
    # the literal string "resolved".
    unresolved = sum(
        1
        for r in rows
        if r.reason_category is not None and r.status != "resolved"
    )

    # Aggregate per reason_category.
    categories: Dict[
        str,
        Dict[
            str,
            Any,
        ],
    ] = {}
    for r in rows:
        cat = r.reason_category
        if cat is None:
            continue

        cat_data = categories.setdefault(
            cat,
            {
                "total": 0,
                "by_status": {},  # status -> count
                "resolution_hours": [],  # List[float]
            },
        )
        cat_data["total"] += 1

        st = r.status
        cat_data["by_status"][st] = cat_data["by_status"].get(st, 0) + 1

        if r.resolved_at and r.created_at:
            delta = r.resolved_at - r.created_at
            if isinstance(delta, datetime):
                # defensive: should be timedelta, not datetime
                continue
            hours = delta.total_seconds() / 3600.0
            cat_data["resolution_hours"].append(hours)

    # Build the final list.
    by_reason_category: List[Dict[str, Any]] = []
    for cat, data in categories.items():
        hrs = data["resolution_hours"]
        median: Optional[float] = None
        if hrs:
            hrs.sort()
            n = len(hrs)
            mid = n // 2
            if n % 2:
                median = hrs[mid]
            else:
                median = (hrs[mid - 1] + hrs[mid]) / 2.0

        by_status_list = [
            {"status": st, "count": cnt} for st, cnt in data["by_status"].items()
        ]

        by_reason_category.append(
            {
                "reason_category": cat,
                "total": data["total"],
                "by_status": by_status_list,
                "median_resolution_hours": median,
            }
        )

    return {
        "total": total,
        "by_reason_category": by_reason_category,
        "unresolved": unresolved,
    }