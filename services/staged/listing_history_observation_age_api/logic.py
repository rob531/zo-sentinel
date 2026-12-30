"""logic.py -- listing-history observation-age aggregation over the real app database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


BUCKET_ORDER = ("0_1d", "1_7d", "7_30d", "30_90d", "90d_plus")
_ONE_DAY = timedelta(days=1)


def _bucket_for_age(age: timedelta) -> str:
    if age < _ONE_DAY:
        return "0_1d"
    if age < timedelta(days=7):
        return "1_7d"
    if age < timedelta(days=30):
        return "7_30d"
    if age < timedelta(days=90):
        return "30_90d"
    return "90d_plus"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _build_result(
    rows: Iterable[Tuple[datetime, str]], now: datetime
) -> Dict[str, object]:
    counts = {bucket: 0 for bucket in BUCKET_ORDER}
    servers = {bucket: set() for bucket in BUCKET_ORDER}

    for observed_at, server_id in rows:
        age = now - _as_utc(observed_at)
        bucket = _bucket_for_age(age)
        counts[bucket] += 1
        servers[bucket].add(server_id)

    buckets: List[Dict[str, object]] = [
        {
            "bucket": bucket,
            "rows": counts[bucket],
            "distinct_servers": len(servers[bucket]),
        }
        for bucket in BUCKET_ORDER
    ]
    return {"total": sum(counts.values()), "buckets": buckets}


def observation_age_histogram(db: Session) -> Dict[str, object]:
    """Return observation-age row counts and distinct servers for each age bucket."""
    rows = db.execute(
        select(McpListingHistory.observed_at, McpListingHistory.server_id)
    ).all()
    return _build_result(
        ((observed_at, server_id) for observed_at, server_id in rows),
        datetime.now(timezone.utc),
    )


listing_history_observation_age = observation_age_histogram
observation_age_distribution = observation_age_histogram
compute_observation_age = observation_age_histogram


if __name__ == "__main__":
    now = datetime.now(timezone.utc)
    sample_rows = [
        (now - timedelta(hours=1), "server-1"),
        (now - timedelta(days=2), "server-2"),
        (now - timedelta(days=10), "server-3"),
        (now - timedelta(days=45), "server-4"),
        (now - timedelta(days=200), "server-5"),
    ]
    sample_result = _build_result(sample_rows, now)
    assert sample_result["total"] == 5
    assert [entry["rows"] for entry in sample_result["buckets"]] == [1, 1, 1, 1, 1]
    assert [entry["distinct_servers"] for entry in sample_result["buckets"]] == [
        1,
        1,
        1,
        1,
        1,
    ]
    print("PASS")