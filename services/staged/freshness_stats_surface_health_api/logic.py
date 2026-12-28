"""logic.py -- the service's data/computation layer (one concern, one file).

Imports the real application data layer and computes a read-only freshness
summary for each surface.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _isoformat(value: datetime) -> str:
    """Serialize a datetime as an ISO 8601 string."""
    return _as_utc(value).isoformat()


def _is_stale(computed_at: datetime, compute_seconds: float, now: datetime) -> bool:
    """Return whether a surface exceeds either freshness threshold."""
    return compute_seconds > 300.0 or (now - _as_utc(computed_at)) > timedelta(seconds=3600)


def get_surface_health(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Build the surface freshness response from the real freshness_stats table."""
    server_now = _as_utc(now or datetime.now(timezone.utc))

    rows = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.payload,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        ).order_by(FreshnessStat.surface.asc())
    ).all()

    surfaces: list[Dict[str, Any]] = []
    slowest_surface: Optional[str] = None
    slowest_compute_seconds = 0.0

    for surface, _payload, computed_at, compute_seconds in rows:
        normalized_computed_at = _as_utc(computed_at)
        normalized_compute_seconds = float(compute_seconds)
        stale_flag = _is_stale(
            normalized_computed_at, normalized_compute_seconds, server_now
        )

        surfaces.append(
            {
                "surface": str(surface),
                "computed_at": _isoformat(normalized_computed_at),
                "compute_seconds": normalized_compute_seconds,
                "stale_flag": stale_flag,
            }
        )

        if slowest_surface is None or normalized_compute_seconds > slowest_compute_seconds:
            slowest_surface = str(surface)
            slowest_compute_seconds = normalized_compute_seconds

    summary = {
        "total_surfaces": len(surfaces),
        "stale_surfaces": sum(1 for item in surfaces if item["stale_flag"]),
        "slowest_surface": slowest_surface,
        "slowest_compute_seconds": slowest_compute_seconds,
    }

    return {
        "generated_at": _isoformat(server_now),
        "summary": summary,
        "surfaces": surfaces,
    }


def build_surface_health(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the build_* naming convention."""
    return get_surface_health(db, now=now)


if __name__ == "__main__":
    reference_time = datetime.now(timezone.utc)
    assert _is_stale(
        reference_time - timedelta(seconds=3601), 12.0, reference_time
    )
    assert not _is_stale(reference_time, 12.0, reference_time)
    assert _is_stale(reference_time, 900.0, reference_time)
    print("PASS")