"""Data and computation layer for listing SHA-256 duplicate detection."""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def listing_sha256_duplicates(db: Session, min_group: int = 2) -> Dict[str, object]:
    """Return listing-hash groups meeting the requested minimum group size."""
    minimum = int(min_group)
    rows = db.execute(
        select(
            McpListingHistory.listing_sha256.label("listing_sha256"),
            func.count().label("rows"),
            func.count(func.distinct(McpListingHistory.server_id)).label("servers"),
            func.array_agg(func.distinct(McpListingHistory.server_id)).label(
                "server_ids"
            ),
        )
        .where(McpListingHistory.listing_sha256.is_not(None))
        .group_by(McpListingHistory.listing_sha256)
        .having(func.count() >= minimum)
        .order_by(
            func.count().desc(),
            McpListingHistory.listing_sha256.asc(),
        )
    ).all()

    groups: List[Dict[str, object]] = []
    rows_involved = 0
    for listing_sha256, row_count, server_count, server_ids in rows:
        row_count = int(row_count)
        rows_involved += row_count
        groups.append(
            {
                "listing_sha256": str(listing_sha256),
                "rows": row_count,
                "servers": int(server_count),
                "server_ids": [str(server_id) for server_id in (server_ids or [])],
            }
        )

    return {
        "min_group": minimum,
        "groups": groups,
        "group_count": len(groups),
        "rows_involved": rows_involved,
    }


def compute_listing_sha256_duplicates(
    db: Session, min_group: int = 2
) -> Dict[str, object]:
    """Compatibility wrapper for the listing SHA-256 duplicate computation."""
    return listing_sha256_duplicates(db, min_group=min_group)


def find_sha256_duplicates(
    db: Session, min_group: int = 2
) -> Dict[str, object]:
    """Compatibility wrapper for callers using the shorter service name."""
    return listing_sha256_duplicates(db, min_group=min_group)


def sha256_duplicate_groups(
    db: Session, min_group: int = 2
) -> Dict[str, object]:
    """Compatibility wrapper for callers using group-oriented naming."""
    return listing_sha256_duplicates(db, min_group=min_group)