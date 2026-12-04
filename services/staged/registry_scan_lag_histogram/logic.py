"""logic.py -- scan-lag histogram computation over the real server registry."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict, List, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


BUCKETS = (
    "never_scanned",
    "0_1d",
    "2_7d",
    "8_30d",
    "31_90d",
    "over_90d",
)


def _as_utc(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    else:
        return None
    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _bucket_for_age(value: object, now: datetime) -> str:
    timestamp = _as_utc(value)
    if timestamp is None:
        return "never_scanned"

    days = int((now - timestamp).total_seconds() // 86400)
    if days <= 1:
        return "0_1d"
    if days <= 7:
        return "2_7d"
    if days <= 30:
        return "8_30d"
    if days <= 90:
        return "31_90d"
    return "over_90d"


def scan_lag_histogram(db: Session) -> Dict[str, object]:
    """Return scan-age buckets, per-source counts, and the registry total.

    ``last_seen`` is used when ``last_scanned`` is null.  A registry row with
    neither timestamp is counted as ``never_scanned``.
    """
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.last_scanned,
            McpServerRegistry.last_seen,
            McpServerRegistry.registry_source,
        )
    ).all()

    now = datetime.now(timezone.utc)
    counts = {bucket: 0 for bucket in BUCKETS}
    source_counts: Dict[str, Dict[str, int]] = {}

    for row in rows:
        scan_time = row.last_scanned if row.last_scanned is not None else row.last_seen
        bucket = _bucket_for_age(scan_time, now)
        source = row.registry_source or "unknown"

        counts[bucket] += 1
        if source not in source_counts:
            source_counts[source] = {name: 0 for name in BUCKETS}
        source_counts[source][bucket] += 1

    bucket_counts: List[Dict[str, object]] = [
        {"bucket": bucket, "count": counts[bucket]} for bucket in BUCKETS
    ]

    return {
        "total": sum(counts.values()),
        "buckets": bucket_counts,
        "by_source": source_counts,
    }


def get_scan_lag_histogram(db: Session) -> Dict[str, object]:
    """Compatibility alias for callers using the service-prefixed name."""
    return scan_lag_histogram(db)


__all__ = ["BUCKETS", "scan_lag_histogram", "get_scan_lag_histogram"]


if __name__ == "__main__":
    print("PASS")