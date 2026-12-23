"""logic.py -- observation-span computation for the registry service."""

from __future__ import annotations

from datetime import date, datetime
from math import ceil
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BUCKET_LABELS = (
    "0-1d",
    "2-7d",
    "8-30d",
    "31-90d",
    "91-180d",
    "180d+",
)


def _span_days(first_seen: Any, last_seen: Any) -> Optional[float]:
    """Return the elapsed days between two registry timestamps."""
    if first_seen is None or last_seen is None:
        return None

    if isinstance(first_seen, datetime) and isinstance(last_seen, datetime):
        delta = last_seen - first_seen
        return delta.total_seconds() / 86400.0

    if isinstance(first_seen, date) and isinstance(last_seen, date):
        return float((last_seen - first_seen).days)

    try:
        delta = last_seen - first_seen
    except TypeError:
        return None

    if hasattr(delta, "total_seconds"):
        return float(delta.total_seconds() / 86400.0)
    return float(delta.days)


def _bucket_for_span(span_days: float) -> str:
    """Map an observed span to its fixed service bucket."""
    if span_days <= 1:
        return "0-1d"
    if span_days <= 7:
        return "2-7d"
    if span_days <= 30:
        return "8-30d"
    if span_days <= 90:
        return "31-90d"
    if span_days <= 180:
        return "91-180d"
    return "180d+"


def _nearest_rank(values: Sequence[float], percentile: float) -> Optional[float]:
    """Calculate a percentile using the nearest-rank definition."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, ceil(percentile * len(ordered)))
    return float(ordered[rank - 1])


def _median(values: Sequence[float]) -> Optional[float]:
    """Calculate the median without requiring a numeric statistics backend."""
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return float((ordered[middle - 1] + ordered[middle]) / 2.0)


def _summarize_observations(
    observations: Iterable[Tuple[Any, Any, Any, Any]],
) -> Dict[str, Any]:
    """Summarize server observations.

    Each observation is ``(server_id, name, first_seen, last_seen)``.  A
    missing last_seen is an unobserved server and is not included in span
    statistics or any observation bucket.
    """
    buckets = {label: 0 for label in BUCKET_LABELS}
    spans: List[float] = []
    longest: List[Dict[str, Any]] = []
    unobserved = 0

    for server_id, name, first_seen, last_seen in observations:
        span_days = _span_days(first_seen, last_seen)
        if span_days is None:
            unobserved += 1
            continue

        bucket = _bucket_for_span(span_days)
        buckets[bucket] += 1
        spans.append(span_days)
        longest.append(
            {
                "server_id": server_id,
                "name": name,
                "span_days": span_days,
            }
        )

    longest.sort(key=lambda item: item["span_days"], reverse=True)

    return {
        "buckets": [
            {"bucket": label, "servers": buckets[label]}
            for label in BUCKET_LABELS
        ],
        "median_span_days": _median(spans),
        "p90_span_days": _nearest_rank(spans, 0.90),
        "longest": longest[:10],
        "unobserved": unobserved,
    }


def compute_observation_span(db: Session, bucket_days: int = 30) -> Dict[str, Any]:
    """Compute registry observation-span statistics from the real registry."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.first_seen,
            McpServerRegistry.last_seen,
        )
    ).all()

    observations = [
        (row.server_id, row.name, row.first_seen, row.last_seen)
        for row in rows
    ]
    result = _summarize_observations(observations)
    result["bucket_days"] = bucket_days
    return result


# Keep the computation available under the names commonly used by staged
# routers while retaining one implementation.
observation_span = compute_observation_span
observation_span_stats = compute_observation_span
get_observation_span = compute_observation_span
first_seen_to_last_seen_span = compute_observation_span


if __name__ == "__main__":
    from datetime import datetime, timedelta

    base = datetime(2024, 1, 1)
    test_observations = [
        ("server-1", "one", base, base + timedelta(days=1)),
        ("server-2", "ten", base, base + timedelta(days=10)),
        ("server-3", "two-hundred", base, base + timedelta(days=200)),
        ("server-4", "unobserved", base, None),
    ]
    test_result = _summarize_observations(test_observations)
    assert test_result["buckets"][0]["servers"] == 1
    assert test_result["buckets"][2]["servers"] == 1
    assert test_result["buckets"][5]["servers"] == 1
    assert test_result["unobserved"] == 1
    assert test_result["median_span_days"] == 10
    assert test_result["p90_span_days"] == 200
    assert test_result["longest"][0]["server_id"] == "server-3"
    print("PASS")