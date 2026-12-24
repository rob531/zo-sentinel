from __future__ import annotations

from datetime import datetime
from math import floor
from statistics import median
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import VulnAdvisory


_BUCKETS = (
    "under_1h",
    "1_to_6h",
    "6_to_24h",
    "1_to_3d",
    "over_3d",
)


def _percentile(values: Sequence[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = floor(position)
    upper = lower + 1
    if upper >= len(ordered):
        return float(ordered[lower])
    fraction = position - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def _lag_hours(published_at: Any, fetched_at: Any) -> float | None:
    if not isinstance(published_at, datetime) or not isinstance(fetched_at, datetime):
        return None
    try:
        return (fetched_at - published_at).total_seconds() / 3600.0
    except TypeError:
        if published_at.tzinfo is None and fetched_at.tzinfo is not None:
            published_at = published_at.replace(tzinfo=fetched_at.tzinfo)
        elif fetched_at.tzinfo is None and published_at.tzinfo is not None:
            fetched_at = fetched_at.replace(tzinfo=published_at.tzinfo)
        try:
            return (fetched_at - published_at).total_seconds() / 3600.0
        except TypeError:
            return None


def _bucket_for(lag_hours: float) -> str:
    if lag_hours < 1:
        return "under_1h"
    if lag_hours <= 6:
        return "1_to_6h"
    if lag_hours <= 24:
        return "6_to_24h"
    if lag_hours <= 72:
        return "1_to_3d"
    return "over_3d"


def _build_distribution(
    records: Iterable[Tuple[str | None, Any, Any]],
) -> Dict[str, Any]:
    records = list(records)
    valid_lags: List[float] = []
    feed_lags: Dict[str, List[float]] = {}
    bucket_counts: Dict[str, int] = {bucket: 0 for bucket in _BUCKETS}

    for feed, published_at, fetched_at in records:
        lag_hours = _lag_hours(published_at, fetched_at)
        if lag_hours is None:
            continue
        valid_lags.append(lag_hours)
        feed_name = feed or "unknown"
        feed_lags.setdefault(feed_name, []).append(lag_hours)
        bucket_counts[_bucket_for(lag_hours)] += 1

    by_feed = []
    for feed in sorted(feed_lags):
        lags = feed_lags[feed]
        by_feed.append(
            {
                "feed": feed,
                "advisories": len(lags),
                "median_lag_hours": float(median(lags)),
                "max_lag_hours": float(max(lags)),
            }
        )

    return {
        "advisories": len(records),
        "lag_hours": {
            "min": float(min(valid_lags)) if valid_lags else 0.0,
            "median": float(median(valid_lags)) if valid_lags else 0.0,
            "p90": _percentile(valid_lags, 0.90),
            "max": float(max(valid_lags)) if valid_lags else 0.0,
        },
        "buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in _BUCKETS
        ],
        "by_feed": by_feed,
    }


def fetch_lag_distribution(db: Session) -> Dict[str, Any]:
    """Compute advisory fetch-lag distribution from the real advisory table."""
    rows = db.execute(
        select(
            VulnAdvisory.feed,
            VulnAdvisory.published_at,
            VulnAdvisory.fetched_at,
        )
    ).all()
    return _build_distribution(
        (feed, published_at, fetched_at)
        for feed, published_at, fetched_at in rows
    )


if __name__ == "__main__":
    from datetime import timezone

    seeded = [
        (
            "feed-a",
            datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc),
            datetime(2024, 1, 1, 0, 30, tzinfo=timezone.utc),
        ),
        (
            "feed-a",
            datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc),
            datetime(2024, 1, 1, 5, 0, tzinfo=timezone.utc),
        ),
        (
            "feed-b",
            datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc),
            datetime(2024, 1, 3, 0, 0, tzinfo=timezone.utc),
        ),
        (
            "feed-b",
            datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc),
            datetime(2024, 1, 5, 0, 0, tzinfo=timezone.utc),
        ),
    ]
    result = _build_distribution(seeded)
    assert result["advisories"] == 4
    assert {item["bucket"]: item["count"] for item in result["buckets"]} == {
        "under_1h": 1,
        "1_to_6h": 1,
        "6_to_24h": 0,
        "1_to_3d": 1,
        "over_3d": 1,
    }
    assert result["by_feed"][0]["feed"] == "feed-a"
    assert result["by_feed"][0]["median_lag_hours"] == 2.75
    print("PASS")