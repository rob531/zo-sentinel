"""logic.py -- recency computation for the MCP server registry.

Reads only the registry fields needed to measure scan freshness and computes
stable age buckets for dashboard consumers.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


_BUCKETS = ("<24h", "1-7d", "7-30d", "30-90d", ">90d", "never")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _as_utc(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        return _as_utc(parsed)
    raise TypeError("last_scanned must be an ISO 8601 string, datetime, or None")


def compute_recency_buckets(rows: List[dict], now: datetime) -> Dict[str, Any]:
    """Compute registry scan-age buckets.

    Rows containing a null ``last_scanned`` value are counted as never
    scanned. Timestamps are compared against the supplied aware UTC time.
    """
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    counts = {bucket: 0 for bucket in _BUCKETS}
    scanned = 0
    never_scanned = 0

    for row in rows:
        timestamp = _parse_timestamp(row.get("last_scanned"))
        if timestamp is None:
            never_scanned += 1
            counts["never"] += 1
            continue

        scanned += 1
        age_seconds = (now - timestamp).total_seconds()
        if age_seconds < 24 * 60 * 60:
            bucket = "<24h"
        elif age_seconds < 7 * 24 * 60 * 60:
            bucket = "1-7d"
        elif age_seconds < 30 * 24 * 60 * 60:
            bucket = "7-30d"
        elif age_seconds < 90 * 24 * 60 * 60:
            bucket = "30-90d"
        else:
            bucket = ">90d"
        counts[bucket] += 1

    return {
        "buckets": [
            {"bucket": bucket, "count": counts[bucket]}
            for bucket in _BUCKETS
        ],
        "total": len(rows),
        "scanned": scanned,
        "never_scanned": never_scanned,
    }


def fetch_recency_rows(
    db: Session,
    source: Optional[str] = None,
    limit: int = 50000,
) -> List[dict]:
    """Read the limited registry fields used by the recency computation."""
    bounded_limit = max(0, min(int(limit), 50000))
    statement = select(
        McpServerRegistry.server_id,
        McpServerRegistry.last_scanned,
        McpServerRegistry.scan_count,
        McpServerRegistry.registry_source,
    )
    if source is not None:
        statement = statement.where(McpServerRegistry.registry_source == source)
    statement = statement.limit(bounded_limit)

    result = db.execute(statement).mappings().all()
    return [dict(row) for row in result]


# Backwards-compatible descriptive alias for callers that prefer a query name.
load_recency_rows = fetch_recency_rows


if __name__ == "__main__":
    from datetime import timedelta

    test_now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    test_rows = [
        {"server_id": "a", "last_scanned": (test_now - timedelta(hours=2)).isoformat(), "scan_count": 1, "registry_source": "test"},
        {"server_id": "b", "last_scanned": (test_now - timedelta(days=3)).isoformat(), "scan_count": 1, "registry_source": "test"},
        {"server_id": "c", "last_scanned": (test_now - timedelta(days=40)).isoformat(), "scan_count": 1, "registry_source": "test"},
        {"server_id": "d", "last_scanned": (test_now - timedelta(days=200)).isoformat(), "scan_count": 1, "registry_source": "test"},
        {"server_id": "e", "last_scanned": None, "scan_count": 0, "registry_source": "test"},
        {"server_id": "f", "last_scanned": None, "scan_count": 0, "registry_source": "test"},
    ]
    result = compute_recency_buckets(test_rows, test_now)
    assert result["total"] == 6
    assert result["scanned"] == 4
    assert result["never_scanned"] == 2
    assert next(item["count"] for item in result["buckets"] if item["bucket"] == "never") == 2
    assert next(item["count"] for item in result["buckets"] if item["bucket"] == ">90d") == 1
    print("PASS")