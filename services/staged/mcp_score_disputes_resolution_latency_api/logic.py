"""logic.py -- resolution-latency computation for score disputes."""
from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Dict, Iterable, List, Sequence, Tuple, Union

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

Number = Union[int, float]


def _elapsed_hours(created_at: datetime, resolved_at: datetime) -> float:
    return (resolved_at - created_at).total_seconds() / 3600.0


def _percentile(values: Sequence[float], percentile: float) -> float:
    """Return a linearly interpolated percentile."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def _summary(rows: Iterable[Tuple[object, datetime, datetime | None]]) -> Dict[str, Number]:
    latencies: List[float] = []
    unresolved = 0

    for status, created_at, resolved_at in rows:
        is_resolved = (
            status is not None
            and str(status).strip().lower() == "resolved"
            and resolved_at is not None
            and created_at is not None
        )
        if is_resolved:
            latencies.append(_elapsed_hours(created_at, resolved_at))
        else:
            unresolved += 1

    if latencies:
        mean_hours = sum(latencies) / len(latencies)
        median_hours = float(median(latencies))
        p90_hours = _percentile(latencies, 0.90)
    else:
        mean_hours = 0.0
        median_hours = 0.0
        p90_hours = 0.0

    return {
        "resolved": len(latencies),
        "unresolved": unresolved,
        "mean_hours": float(mean_hours),
        "median_hours": median_hours,
        "p90_hours": p90_hours,
    }


def resolution_latency_stats(db: Session) -> Dict[str, Number]:
    """Compute resolution-latency statistics from score disputes."""
    rows = db.execute(
        select(
            McpScoreDispute.status,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
    ).all()
    return _summary(rows)


def get_resolution_latency_stats(db: Session) -> Dict[str, Number]:
    return resolution_latency_stats(db)


def compute_resolution_latency(db: Session) -> Dict[str, Number]:
    return resolution_latency_stats(db)


def resolution_latency(db: Session) -> Dict[str, Number]:
    return resolution_latency_stats(db)


if __name__ == "__main__":
    test_rows = [
        ("resolved", datetime(2024, 1, 1, 0, 0), datetime(2024, 1, 1, 2, 0)),
        ("resolved", datetime(2024, 1, 2, 0, 0), datetime(2024, 1, 2, 4, 0)),
        ("unresolved", datetime(2024, 1, 3, 0, 0), None),
    ]
    result = _summary(test_rows)
    assert result["resolved"] == 2
    assert result["unresolved"] == 1
    assert result["mean_hours"] == 3.0
    assert result["median_hours"] == 3.0
    assert result["p90_hours"] == 3.8
    print("PASS")