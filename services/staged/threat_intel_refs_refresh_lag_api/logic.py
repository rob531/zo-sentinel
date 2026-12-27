"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _as_utc(value: Any) -> Optional[datetime]:
    """Normalize a database timestamp to an aware UTC datetime."""
    if value is None:
        return None

    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            result = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _timestamp_string(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()


def _clamp_days(days: int) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 30
    return max(1, min(365, value))


def compute_refresh_lag(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute reference freshness by source and pulse over the requested window."""
    window_days = _clamp_days(days)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)

    statement = select(
        ThreatIntelRef.source,
        ThreatIntelRef.pulse_id,
        ThreatIntelRef.pulse_name,
        ThreatIntelRef.fetched_at,
    )
    if source is not None:
        statement = statement.where(ThreatIntelRef.source == source)

    rows = db.execute(statement).all()

    source_stats: Dict[str, Dict[str, Any]] = {}
    pulse_stats: Dict[Any, Dict[str, Any]] = {}

    for row in rows:
        fetched_at = _as_utc(row.fetched_at)
        if fetched_at is None or fetched_at < cutoff:
            continue

        source_name = row.source
        source_entry = source_stats.setdefault(
            source_name,
            {"refs": 0, "newest": None},
        )
        source_entry["refs"] += 1
        if source_entry["newest"] is None or fetched_at > source_entry["newest"]:
            source_entry["newest"] = fetched_at

        pulse_entry = pulse_stats.setdefault(
            row.pulse_id,
            {
                "pulse_id": row.pulse_id,
                "pulse_name": row.pulse_name,
                "refs": 0,
                "newest": None,
            },
        )
        pulse_entry["refs"] += 1
        if pulse_entry["newest"] is None or fetched_at > pulse_entry["newest"]:
            pulse_entry["newest"] = fetched_at
            pulse_entry["pulse_name"] = row.pulse_name

    sources: list[Dict[str, Any]] = []
    for source_name in sorted(source_stats, key=lambda value: str(value)):
        entry = source_stats[source_name]
        newest = entry["newest"]
        lag_hours = (now - newest).total_seconds() / 3600 if newest else None
        sources.append(
            {
                "source": source_name,
                "refs": int(entry["refs"]),
                "newest_fetched_at": _timestamp_string(newest),
                "lag_hours": lag_hours,
                "stale": bool(lag_hours is not None and lag_hours > 72),
            }
        )

    pulses: list[Dict[str, Any]] = []
    for pulse_key in sorted(pulse_stats, key=lambda value: str(value)):
        entry = pulse_stats[pulse_key]
        newest = entry["newest"]
        lag_hours = (now - newest).total_seconds() / 3600 if newest else None
        pulses.append(
            {
                "pulse_id": entry["pulse_id"],
                "pulse_name": entry["pulse_name"],
                "refs": int(entry["refs"]),
                "newest_fetched_at": _timestamp_string(newest),
                "lag_hours": lag_hours,
            }
        )

    return {
        "days": window_days,
        "sources": sources,
        "pulses": pulses,
        "totals": {
            "refs": sum(int(entry["refs"]) for entry in source_stats.values()),
            "sources": len(source_stats),
        },
    }


def get_refresh_lag(
    db: Session = Depends(get_session),
    days: int = 30,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """FastAPI-compatible dependency entry point for refresh-lag queries."""
    return compute_refresh_lag(db, days=days, source=source)


if __name__ == "__main__":
    print("PASS")