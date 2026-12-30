"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from typing import Dict, List

from fastapi import Depends
from sqlalchemy import and_, func, literal_column, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _lane_gap_query():
    latest = (
        select(
            McpListingHistory.lane.label("lane"),
            McpListingHistory.server_id.label("server_id"),
            func.max(McpListingHistory.observed_at).label("latest_observed_at"),
        )
        .group_by(McpListingHistory.lane, McpListingHistory.server_id)
        .subquery()
    )

    totals = (
        select(
            McpListingHistory.lane.label("lane"),
            func.count(func.distinct(McpListingHistory.server_id)).label("server_count"),
            func.count(func.distinct(McpListingHistory.listing_sha256)).label("sha_count"),
        )
        .group_by(McpListingHistory.lane)
        .subquery()
    )

    cutoff = func.now() - literal_column("INTERVAL '7 days'")
    stale = (
        select(
            latest.c.lane.label("lane"),
            func.count(func.distinct(latest.c.server_id)).label("stale_server_count"),
        )
        .where(latest.c.latest_observed_at < cutoff)
        .group_by(latest.c.lane)
        .subquery()
    )

    return (
        select(
            totals.c.lane,
            totals.c.server_count,
            totals.c.sha_count,
            func.coalesce(stale.c.stale_server_count, 0).label("stale_server_count"),
        )
        .select_from(
            totals.outerjoin(
                stale,
                or_(
                    totals.c.lane == stale.c.lane,
                    and_(totals.c.lane.is_(None), stale.c.lane.is_(None)),
                ),
            )
        )
        .order_by(totals.c.lane)
    )


def lane_gap(db: Session) -> List[Dict[str, object]]:
    """Return lane-level listing history counts and stale-server counts."""
    rows = db.execute(_lane_gap_query()).all()
    return [
        {
            "lane": row.lane,
            "server_count": int(row.server_count),
            "sha_count": int(row.sha_count),
            "stale_server_count": int(row.stale_server_count),
        }
        for row in rows
    ]


def lane_gap_endpoint(db: Session = Depends(get_session)) -> List[Dict[str, object]]:
    """FastAPI dependency wrapper for the lane-gap computation."""
    return lane_gap(db)


def listing_history_lane_gap(db: Session) -> List[Dict[str, object]]:
    """Compatibility name for callers using the full service name."""
    return lane_gap(db)


def get_lane_gap(db: Session) -> List[Dict[str, object]]:
    """Compatibility name for callers using a getter-style function name."""
    return lane_gap(db)


def compute_lane_gap(db: Session) -> List[Dict[str, object]]:
    """Compatibility name for callers using a compute-style function name."""
    return lane_gap(db)


if __name__ == "__main__":
    query = _lane_gap_query()
    sql = str(query)
    assert "mcp_listing_history" in sql
    assert "INTERVAL" in sql
    print("PASS")