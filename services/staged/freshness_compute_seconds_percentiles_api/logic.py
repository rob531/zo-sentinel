"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def fetch_compute_seconds_rows(db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """Read freshness compute timings from the real application table."""
    records = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.compute_seconds,
            FreshnessStat.computed_at,
        ).order_by(FreshnessStat.computed_at)
    ).all()
    return [
        {
            "surface": surface,
            "compute_seconds": compute_seconds,
            "computed_at": computed_at,
        }
        for surface, compute_seconds, computed_at in records
    ]


def _as_timestamp(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return "" if value is None else str(value)


def _nearest_rank(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    rank = max(1, math.ceil(percentile * len(values)))
    return values[min(rank, len(values)) - 1]


def summarise_compute_seconds(rows: list[dict]) -> dict:
    """Summarise compute timings by surface using nearest-rank percentiles."""
    grouped: dict[str, list[float]] = {}
    latest: dict[str, str] = {}

    for row in rows:
        surface = str(row["surface"])
        compute_seconds = float(row["compute_seconds"])
        grouped.setdefault(surface, []).append(compute_seconds)

        timestamp = _as_timestamp(row.get("computed_at"))
        if timestamp > latest.get(surface, ""):
            latest[surface] = timestamp

    by_surface: list[dict[str, Any]] = []
    for surface, values in grouped.items():
        ordered = sorted(values)
        by_surface.append(
            {
                "surface": surface,
                "p50": _nearest_rank(ordered, 0.50),
                "p90": _nearest_rank(ordered, 0.90),
                "max": ordered[-1],
                "last_computed_at": latest.get(surface, ""),
            }
        )

    by_surface.sort(key=lambda item: (-item["p50"], item["surface"]))
    slowest = by_surface[0] if by_surface else None

    return {
        "surfaces": len(by_surface),
        "total_rows": len(rows),
        "by_surface": by_surface,
        "slowest_surface": slowest["surface"] if slowest else "",
        "slowest_p50": slowest["p50"] if slowest else 0.0,
    }


def _self_test() -> None:
    rows = [
        {
            "surface": "seeded-surface",
            "compute_seconds": value,
            "computed_at": f"2025-01-01T00:00:{index:02d}",
        }
        for index, value in enumerate((1.0, 2.0, 3.0, 10.0))
    ]
    summary = summarise_compute_seconds(rows)
    surface = summary["by_surface"][0]

    assert surface["p50"] == 2.0
    assert surface["p90"] == 10.0
    assert surface["max"] == 10.0
    assert summary["slowest_surface"] == "seeded-surface"
    assert summary["slowest_p50"] == 2.0
    assert summary["surfaces"] == 1
    assert summary["total_rows"] == 4
    print("PASS")


if __name__ == "__main__":
    _self_test()