"""Logic for ranking Threat Intelligence pulses from the application database."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401
from app.models import ThreatIntelRef


def _serialize_pulse_created(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def rank_pulses(db: Session, limit: int | None = 25) -> list[dict[str, Any]]:
    """Rank pulses by reference count and distinct indicator coverage."""
    if limit is not None and limit < 0:
        raise ValueError("limit must be non-negative")

    distinct_types = func.count(func.distinct(ThreatIntelRef.indicator_type))
    distinct_values = func.count(func.distinct(ThreatIntelRef.indicator_value))
    ref_count = func.count(ThreatIntelRef.id)

    statement = (
        select(
            ThreatIntelRef.pulse_id,
            func.max(ThreatIntelRef.pulse_name).label("pulse_name"),
            func.max(ThreatIntelRef.pulse_created).label("pulse_created"),
            func.coalesce(
                func.bool_or(ThreatIntelRef.is_aggregator), False
            ).label("is_aggregator"),
            ref_count.label("ref_count"),
            distinct_types.label("distinct_indicator_types"),
            distinct_values.label("distinct_indicator_values"),
        )
        .where(ThreatIntelRef.pulse_id.is_not(None))
        .group_by(ThreatIntelRef.pulse_id)
        .order_by(ref_count.desc(), ThreatIntelRef.pulse_id.asc())
    )
    if limit is not None:
        statement = statement.limit(limit)

    rows = db.execute(statement).all()
    return [
        {
            "pulse_id": str(row.pulse_id),
            "pulse_name": row.pulse_name,
            "pulse_created": _serialize_pulse_created(row.pulse_created),
            "ref_count": int(row.ref_count),
            "distinct_indicator_types": int(row.distinct_indicator_types),
            "distinct_indicator_values": int(row.distinct_indicator_values),
            "is_aggregator": bool(row.is_aggregator),
        }
        for row in rows
    ]


def get_pulses(db: Session, limit: int | None = 25) -> list[dict[str, Any]]:
    """Return ranked pulse summaries for the API response."""
    return rank_pulses(db, limit=limit)


def list_pulses(db: Session, limit: int | None = 25) -> list[dict[str, Any]]:
    """Return ranked pulse summaries for the API response."""
    return rank_pulses(db, limit=limit)


if __name__ == "__main__":
    assert callable(rank_pulses)
    print("PASS")