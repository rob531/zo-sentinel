"""logic.py -- the service's data/computation layer (one concern, one file).

The service reads the real listing-history table through the app SQLAlchemy
session and computes the lane profile without issuing database writes.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


def listing_history_lane_profile(db: Session) -> Dict[str, Any]:
    """Return observation and mutation counts grouped by listing lane."""
    lane = func.coalesce(
        func.nullif(func.trim(McpListingHistory.lane), ""),
        "unknown",
    )
    mutated = case(
        (
            and_(
                McpListingHistory.changed_fields.is_not(None),
                func.trim(McpListingHistory.changed_fields) != "",
            ),
            1,
        ),
        else_=0,
    )

    rows = db.execute(
        select(
            lane.label("lane"),
            func.count().label("observations"),
            func.count(func.distinct(McpListingHistory.server_id)).label(
                "distinct_servers"
            ),
            func.sum(mutated).label("mutated_observations"),
            func.count(func.distinct(McpListingHistory.registry_source)).label(
                "distinct_sources"
            ),
        )
        .group_by(lane)
        .order_by(lane)
    ).all()

    lanes: List[Dict[str, Any]] = [
        {
            "lane": row.lane or "unknown",
            "observations": int(row.observations or 0),
            "distinct_servers": int(row.distinct_servers or 0),
            "mutated_observations": int(row.mutated_observations or 0),
            "distinct_sources": int(row.distinct_sources or 0),
        }
        for row in rows
    ]

    total_servers = db.execute(
        select(func.count(func.distinct(McpListingHistory.server_id)))
    ).scalar_one()

    return {
        "lanes": lanes,
        "total_observations": sum(item["observations"] for item in lanes),
        "total_servers": int(total_servers or 0),
    }


__all__ = ["listing_history_lane_profile"]