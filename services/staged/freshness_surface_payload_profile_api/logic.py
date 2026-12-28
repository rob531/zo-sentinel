"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real freshness statistics through the application's SQLAlchemy
session and performs the portability-sensitive calculations in Python.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import FreshnessStat


def _payload_key_count(payload: Any) -> int:
    """Return the number of top-level keys in a JSON payload."""
    if isinstance(payload, dict):
        return len(payload)
    return 0


def freshness_surface_payload_profile(db: Session) -> List[Dict[str, Any]]:
    """Build per-surface freshness and payload profiles.

    The aggregate query is limited to portable SQL aggregate functions.  The
    median and JSON payload inspection are intentionally performed in Python.
    """
    now = datetime.now(timezone.utc)

    aggregate_rows = db.execute(
        select(
            FreshnessStat.surface,
            func.count(FreshnessStat.surface),
            func.avg(FreshnessStat.compute_seconds),
            func.max(FreshnessStat.compute_seconds),
            func.max(FreshnessStat.computed_at),
        )
        .group_by(FreshnessStat.surface)
        .order_by(FreshnessStat.surface)
    ).all()

    payload_rows = db.execute(
        select(FreshnessStat.surface, FreshnessStat.payload)
        .order_by(FreshnessStat.surface)
    ).all()

    payloads_by_surface: Dict[str, List[Any]] = {}
    for surface, payload in payload_rows:
        payloads_by_surface.setdefault(str(surface), []).append(payload)

    output: List[Dict[str, Any]] = []
    for surface, entries, avg_compute_seconds, max_compute_seconds, latest_computed_at in aggregate_rows:
        surface_name = str(surface)
        payloads = payloads_by_surface.get(surface_name, [])
        key_counts = [_payload_key_count(payload) for payload in payloads]
        payload_key_count = sum(key_counts)

        if latest_computed_at is None:
            age_seconds = None
        else:
            computed_at = latest_computed_at
            if computed_at.tzinfo is None:
                computed_at = computed_at.replace(tzinfo=timezone.utc)
            age_seconds = max(0.0, (now - computed_at).total_seconds())

        compute_values = []
        # The grouped aggregate supplies the average and maximum; the individual
        # values are not needed for the portable median calculation here.
        # A separate aggregate query is used for the median input.
        median_rows = db.execute(
            select(FreshnessStat.compute_seconds)
            .where(FreshnessStat.surface == surface)
        ).scalars().all()
        compute_values.extend(float(value) for value in median_rows if value is not None)

        output.append(
            {
                "surface": surface_name,
                "entries": int(entries),
                "avg_compute_seconds": float(avg_compute_seconds) if avg_compute_seconds is not None else None,
                "median_compute_seconds": float(median(compute_values)) if compute_values else None,
                "max_compute_seconds": float(max_compute_seconds) if max_compute_seconds is not None else None,
                "age_seconds": age_seconds,
                "payload_key_count": payload_key_count,
            }
        )

    return output