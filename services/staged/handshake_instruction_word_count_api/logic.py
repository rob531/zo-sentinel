"""Logic for the handshake instruction-length service."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading


_BUCKETS = ("empty", "1-500", "501-2000", "2001+")


def instruction_length_summary(db: Session) -> Dict[str, object]:
    """Return instruction-length bucket counts for handshake readings."""
    instruction_length = func.length(
        func.coalesce(McpHandshakeReading.instructions, "")
    )
    bucket = case(
        (instruction_length == 0, "empty"),
        (instruction_length <= 500, "1-500"),
        (instruction_length <= 2000, "501-2000"),
        else_="2001+",
    )

    rows = db.execute(
        select(bucket, func.count())
        .select_from(McpHandshakeReading)
        .group_by(bucket)
    ).all()

    counts = {name: 0 for name in _BUCKETS}
    for name, count in rows:
        counts[str(name)] = int(count)

    buckets: List[Dict[str, object]] = [
        {"bucket": name, "count": counts[name]} for name in _BUCKETS
    ]
    total = sum(counts.values())

    return {
        "buckets": buckets,
        "empty": counts["empty"],
        "total": total,
    }


def get_instruction_length_summary(db: Session) -> Dict[str, object]:
    """Compatibility name for callers using the summary naming convention."""
    return instruction_length_summary(db)


def get_instruction_length_buckets(db: Session) -> Dict[str, object]:
    """Compatibility name for callers using the bucket naming convention."""
    return instruction_length_summary(db)


def _bucket_for_length(length: int) -> str:
    if length == 0:
        return "empty"
    if length <= 500:
        return "1-500"
    if length <= 2000:
        return "501-2000"
    return "2001+"


def _self_test() -> None:
    counts = {_BUCKETS[0]: 0, _BUCKETS[1]: 0, _BUCKETS[2]: 0, _BUCKETS[3]: 0}
    for length in (0, 100, 5000):
        counts[_bucket_for_length(length)] += 1

    assert counts["empty"] == 1
    assert counts["1-500"] == 1
    assert counts["2001+"] == 1
    assert sum(counts.values()) == 3
    print("PASS")


if __name__ == "__main__":
    _self_test()