"""Logic for advisory affected-range depth analysis."""

from __future__ import annotations

from typing import Iterable, List, Optional, Sequence, Tuple

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import VulnAdvisory


class AffectedRangeBucket(BaseModel):
    """Number of advisories in an affected-range depth bucket."""

    bucket: str
    advisories: int
    distinct_feeds: int


class AdvisoryFeedCount(BaseModel):
    """Number of advisories belonging to a feed."""

    feed: str
    advisories: int


class AffectedRangeDepthResponse(BaseModel):
    """Response returned by the affected-range depth endpoint."""

    total: int
    buckets: List[AffectedRangeBucket]
    feeds: List[AdvisoryFeedCount]
    max_ranges: int


_BUCKETS = ("0", "1", "2-3", "4-10", "11+")
_BUCKET_NAMES = {
    0: "0",
    1: "1",
    2: "2-3",
    3: "2-3",
    4: "4-10",
    5: "4-10",
    6: "4-10",
    7: "4-10",
    8: "4-10",
    9: "4-10",
    10: "4-10",
}


def _bucket_name(depth: int) -> str:
    """Return the stable bucket label for a range count."""
    if depth >= 11:
        return "11+"
    return _BUCKET_NAMES[depth]


def _range_depth(affected_ranges: object) -> int:
    """Return the number of ranges in a JSON array, treating other values as zero."""
    if not isinstance(affected_ranges, list):
        return 0
    return len(affected_ranges)


def _summarize_rows(
    rows: Iterable[Tuple[Optional[str], object]],
) -> AffectedRangeDepthResponse:
    """Summarize feed and affected-range values already read from the database."""
    bucket_counts = {bucket: 0 for bucket in _BUCKETS}
    bucket_feeds = {bucket: set() for bucket in _BUCKETS}
    feed_counts = {}
    total = 0
    max_ranges = 0

    for feed, affected_ranges in rows:
        depth = _range_depth(affected_ranges)
        bucket = _bucket_name(depth)
        total += 1
        max_ranges = max(max_ranges, depth)
        bucket_counts[bucket] += 1

        if feed is not None:
            feed_name = str(feed)
            bucket_feeds[bucket].add(feed_name)
            feed_counts[feed_name] = feed_counts.get(feed_name, 0) + 1

    return AffectedRangeDepthResponse(
        total=total,
        buckets=[
            AffectedRangeBucket(
                bucket=bucket,
                advisories=bucket_counts[bucket],
                distinct_feeds=len(bucket_feeds[bucket]),
            )
            for bucket in _BUCKETS
        ],
        feeds=[
            AdvisoryFeedCount(feed=feed, advisories=count)
            for feed, count in sorted(feed_counts.items())
        ],
        max_ranges=max_ranges,
    )


def get_affected_range_depth(
    db: Session,
    feed: Optional[str] = None,
    ecosystem: Optional[str] = None,
) -> AffectedRangeDepthResponse:
    """Compute affected-range depth statistics for vulnerability advisories."""
    statement = select(VulnAdvisory.feed, VulnAdvisory.affected_ranges)

    if feed is not None:
        statement = statement.where(VulnAdvisory.feed == feed)
    if ecosystem is not None:
        statement = statement.where(VulnAdvisory.ecosystem == ecosystem)

    rows = db.execute(statement).all()
    return _summarize_rows((row[0], row[1]) for row in rows)


# Compatibility aliases for thin routers and service-level callers.
build_affected_range_depth = get_affected_range_depth
advisory_affected_range_depth = get_affected_range_depth


def _self_test() -> None:
    """Exercise the pure aggregation logic."""
    rows = [
        ("feed-a", [{"version": "1"}]),
        ("feed-a", [{"version": "1"}, {"version": "2"}, {"version": "3"}]),
        ("feed-b", [{"version": str(i)} for i in range(12)]),
        ("feed-b", []),
        ("feed-c", None),
    ]
    result = _summarize_rows(rows)
    assert result.total == 5
    assert next(item for item in result.buckets if item.bucket == "1").advisories == 1
    assert next(item for item in result.buckets if item.bucket == "11+").advisories == 1
    assert result.max_ranges == 12


if __name__ == "__main__":
    _self_test()
    print("PASS")