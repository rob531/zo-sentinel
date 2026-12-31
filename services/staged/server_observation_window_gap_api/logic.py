"""Observation-window gap computation over the real MCP server registry."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

router = APIRouter()

_GAP_BUCKETS = ("0-7d", "8-30d", "31-90d", "90d+")


def _utc_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        result = datetime.fromisoformat(text)
    else:
        return None
    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _days_between(start: Any, end: Any) -> Optional[int]:
    start_dt = _utc_datetime(start)
    end_dt = _utc_datetime(end)
    if start_dt is None or end_dt is None:
        return None
    return max(0, (end_dt - start_dt).days)


def _gap_bucket(gap_days: Optional[int]) -> str:
    if gap_days is None:
        return "unknown"
    if gap_days <= 7:
        return "0-7d"
    if gap_days <= 30:
        return "8-30d"
    if gap_days <= 90:
        return "31-90d"
    return "90d+"


def observation_window_gap(db: Session, limit: int = 100) -> Dict[str, Any]:
    """Build the observation-window report from the authoritative registry."""
    limit = max(1, int(limit))
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.first_seen,
            McpServerRegistry.last_seen,
            McpServerRegistry.last_scanned,
            McpServerRegistry.last_assessed,
            McpServerRegistry.scan_count,
        )
        .order_by(McpServerRegistry.server_id)
        .limit(limit)
    ).all()

    generated_at = datetime.now(timezone.utc)
    servers: List[Dict[str, Any]] = []
    bucket_counts = {bucket: 0 for bucket in _GAP_BUCKETS}
    bucket_counts["unknown"] = 0
    never_seen_again = 0
    stale_over_30d = 0
    stale_over_90d = 0

    for row in rows:
        server_id, first_seen, last_seen, _last_scanned, _last_assessed, _scan_count = row
        gap_days = _days_between(first_seen, last_seen)
        stale_days = _days_between(last_seen, generated_at)

        bucket = _gap_bucket(gap_days)
        bucket_counts[bucket] += 1

        first_dt = _utc_datetime(first_seen)
        last_dt = _utc_datetime(last_seen)
        if first_dt is not None and last_dt is not None and first_dt == last_dt:
            never_seen_again += 1
        if stale_days is not None:
            if stale_days > 30:
                stale_over_30d += 1
            if stale_days > 90:
                stale_over_90d += 1

        servers.append(
            {
                "server_id": server_id,
                "first_seen": first_seen,
                "last_seen": last_seen,
                "gap_days": gap_days,
                "stale_days": stale_days,
            }
        )

    return {
        "generated_at": generated_at,
        "buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in (*_GAP_BUCKETS, "unknown")
        ],
        "summary": {
            "total_servers": len(servers),
            "never_seen_again": never_seen_again,
            "stale_over_30d": stale_over_30d,
            "stale_over_90d": stale_over_90d,
        },
        "servers": servers,
    }


get_observation_window = observation_window_gap
get_observation_window_gap = observation_window_gap
build_observation_window_report = observation_window_gap


@router.get("/registry/observation-window")
def observation_window_endpoint(
    db: Session = Depends(get_session),
    limit: int = Query(default=100, ge=1, le=10000),
) -> Dict[str, Any]:
    return observation_window_gap(db, limit=limit)


if __name__ == "__main__":
    assert _days_between(
        datetime(2025, 1, 1, tzinfo=timezone.utc),
        datetime(2025, 1, 1, tzinfo=timezone.utc),
    ) == 0
    print("PASS")