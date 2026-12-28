"""Logic for threat-intel fetched-at staleness reporting."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ThreatIntelRef


BUCKETS = ("<1h", "1-24h", "1-7d", "7-30d", ">30d")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso_utc(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return _as_utc(value).isoformat(timespec="seconds").replace("+00:00", "Z")


def _bucket_for_age(age_seconds: float) -> str:
    if age_seconds < 3600:
        return "<1h"
    if age_seconds < 24 * 3600:
        return "1-24h"
    if age_seconds < 7 * 24 * 3600:
        return "1-7d"
    if age_seconds < 30 * 24 * 3600:
        return "7-30d"
    return ">30d"


def compute_fetched_staleness(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Compute threat-intel reference staleness from the real reference table."""
    reference_time = _as_utc(now or datetime.now(timezone.utc))
    rows = db.execute(
        select(ThreatIntelRef.fetched_at, ThreatIntelRef.source)
    ).all()

    bucket_counts = {bucket: 0 for bucket in BUCKETS}
    null_fetched_at = 0
    total = len(rows)
    oldest_fetched_at: Optional[datetime] = None
    newest_fetched_at: Optional[datetime] = None
    source_counts: Dict[str, int] = {}
    source_oldest: Dict[str, Optional[datetime]] = {}

    for fetched_at, source in rows:
        source_name = source or "unknown"
        source_counts[source_name] = source_counts.get(source_name, 0) + 1

        if fetched_at is None:
            null_fetched_at += 1
            source_oldest.setdefault(source_name, None)
            continue

        fetched_utc = _as_utc(fetched_at)
        age_seconds = (reference_time - fetched_utc).total_seconds()
        bucket_counts[_bucket_for_age(age_seconds)] += 1

        if oldest_fetched_at is None or fetched_utc < oldest_fetched_at:
            oldest_fetched_at = fetched_utc
        if newest_fetched_at is None or fetched_utc > newest_fetched_at:
            newest_fetched_at = fetched_utc

        current_oldest = source_oldest.get(source_name)
        if current_oldest is None or fetched_utc < current_oldest:
            source_oldest[source_name] = fetched_utc

    by_source: List[Dict[str, Any]] = [
        {
            "source": source,
            "count": count,
            "oldest_fetched_at": _iso_utc(source_oldest.get(source)),
        }
        for source, count in sorted(source_counts.items())
    ]

    return {
        "buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in BUCKETS
        ],
        "stale_count": bucket_counts[">30d"],
        "total": total,
        "oldest_fetched_at": _iso_utc(oldest_fetched_at),
        "newest_fetched_at": _iso_utc(newest_fetched_at),
        "by_source": by_source,
        "null_fetched_at": null_fetched_at,
    }


if __name__ == "__main__":
    reference = datetime(2025, 1, 1, tzinfo=timezone.utc)
    assert _bucket_for_age(0) == "<1h"
    assert _bucket_for_age(3600) == "1-24h"
    assert _bucket_for_age(24 * 3600) == "1-7d"
    assert _bucket_for_age(7 * 24 * 3600) == "7-30d"
    assert _bucket_for_age(30 * 24 * 3600) == ">30d"
    assert _iso_utc(reference) == "2025-01-01T00:00:00Z"
    print("PASS")