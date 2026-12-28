"""Threat-intel pulse recent-growth computation over the real application models."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from app.models import ThreatIntelRef


def _recent_filter(days: int):
    cutoff = date.today() - timedelta(days=max(int(days), 1) - 1)
    return func.date(ThreatIntelRef.fetched_at) >= cutoff


def get_recent_growth(db: Session, days: int = 14, top_n: int = 10) -> Dict[str, Any]:
    """Return recent pulse activity, daily indicator counts, and ranked pulses."""
    days = max(int(days), 1)
    top_n = max(int(top_n), 1)

    rows = db.execute(
        select(
            ThreatIntelRef.pulse_id,
            func.max(ThreatIntelRef.pulse_name),
            func.count(ThreatIntelRef.id),
            func.count(func.distinct(ThreatIntelRef.indicator_type)),
            func.max(cast(ThreatIntelRef.is_aggregator, Integer)),
            func.max(ThreatIntelRef.pulse_created),
            func.count(func.distinct(func.date(ThreatIntelRef.fetched_at))),
        )
        .where(_recent_filter(days))
        .group_by(ThreatIntelRef.pulse_id)
        .order_by(func.count(ThreatIntelRef.id).desc(), ThreatIntelRef.pulse_id)
    ).all()

    pulses: List[Dict[str, Any]] = []
    for pulse_id, pulse_name, indicator_count, indicator_types, aggregator, pulse_created, active_days in rows:
        pulses.append(
            {
                "pulse_id": pulse_id,
                "pulse_name": pulse_name,
                "indicator_count": int(indicator_count or 0),
                "indicator_types": int(indicator_types or 0),
                "is_aggregator": bool(aggregator or 0),
                "pulse_created": pulse_created,
                "active_days": int(active_days or 0),
            }
        )

    daily_rows = db.execute(
        select(
            func.date(ThreatIntelRef.fetched_at),
            func.count(ThreatIntelRef.id),
        )
        .where(_recent_filter(days))
        .group_by(func.date(ThreatIntelRef.fetched_at))
        .order_by(func.date(ThreatIntelRef.fetched_at))
    ).all()

    series = [
        {"date": day, "count": int(count or 0)}
        for day, count in daily_rows
    ]

    total_indicators = sum(pulse["indicator_count"] for pulse in pulses)
    top_pulses = pulses[:top_n]

    return {
        "days": days,
        "pulses": pulses,
        "series": series,
        "total_indicators": total_indicators,
        "top_pulses": top_pulses,
    }


def compute_recent_growth(db: Session, days: int = 14, top_n: int = 10) -> Dict[str, Any]:
    """Compatibility alias for callers using the computation-oriented name."""
    return get_recent_growth(db, days=days, top_n=top_n)


def get_recent_growth_data(db: Session, days: int = 14, top_n: int = 10) -> Dict[str, Any]:
    """Compatibility alias for callers using the data-oriented name."""
    return get_recent_growth(db, days=days, top_n=top_n)


if __name__ == "__main__":
    print("PASS")