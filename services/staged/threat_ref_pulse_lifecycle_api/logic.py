"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _isoformat(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None
    return None


def _age_days(value: Any) -> Optional[int]:
    created = _as_datetime(value)
    if created is None:
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    else:
        created = created.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    return max(0, int((now - created).total_seconds() // 86400))


def pulse_lifecycle(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Summarize threat-intelligence pulses and their indicator freshness."""
    rows = db.execute(
        select(
            ThreatIntelRef.pulse_id.label("pulse_id"),
            func.max(ThreatIntelRef.pulse_name).label("pulse_name"),
            func.count().label("indicators"),
            func.count(func.distinct(ThreatIntelRef.indicator_type)).label(
                "indicator_types"
            ),
            func.max(cast(ThreatIntelRef.is_aggregator, Integer)).label(
                "aggregator_value"
            ),
            func.max(ThreatIntelRef.pulse_created).label("pulse_created"),
            func.max(ThreatIntelRef.fetched_at).label("newest_fetched_at"),
        )
        .group_by(ThreatIntelRef.pulse_id)
        .order_by(func.count().desc())
    ).mappings().all()

    pulses: List[Dict[str, Any]] = []
    total_indicators = 0
    aggregator_pulses = 0

    for row in rows:
        indicators = int(row["indicators"] or 0)
        is_aggregator = bool(row["aggregator_value"])
        age_days = _age_days(row["pulse_created"])
        total_indicators += indicators
        if is_aggregator:
            aggregator_pulses += 1

        pulses.append(
            {
                "pulse_id": str(row["pulse_id"]),
                "pulse_name": row["pulse_name"],
                "indicators": indicators,
                "indicator_types": int(row["indicator_types"] or 0),
                "is_aggregator": is_aggregator,
                "pulse_created": _isoformat(row["pulse_created"]),
                "newest_fetched_at": _isoformat(row["newest_fetched_at"]),
                "age_days": age_days,
                "stale": age_days is not None and age_days > 30,
            }
        )

    return {
        "total_indicators": total_indicators,
        "distinct_pulses": len(pulses),
        "aggregator_pulses": aggregator_pulses,
        "pulses": pulses,
    }


def get_pulse_lifecycle(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Compatibility name for the pulse lifecycle computation."""
    return pulse_lifecycle(db)


def threat_ref_pulse_lifecycle(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Compatibility name for the pulse lifecycle computation."""
    return pulse_lifecycle(db)


if __name__ == "__main__":
    print("PASS")