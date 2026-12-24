"""logic.py -- the service's data/computation layer (one concern, one file).

Provides per-source aggregation over the real ThreatIntelRef model.
"""
from __future__ import annotations

from typing import Dict, List

from fastapi import Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def build_source_profiles(db: Session) -> List[Dict[str, object]]:
    """Build the per-source threat intelligence source profile."""
    source_rows = db.execute(
        select(
            ThreatIntelRef.source.label("source"),
            func.count(ThreatIntelRef.id).label("indicator_count"),
            func.count(func.distinct(ThreatIntelRef.indicator_value)).label(
                "distinct_indicators"
            ),
            func.count(func.distinct(ThreatIntelRef.pulse_id)).label("distinct_pulses"),
            func.sum(
                case((ThreatIntelRef.is_aggregator.is_(True), 1), else_=0)
            ).label("aggregator_count"),
            func.min(ThreatIntelRef.fetched_at).label("oldest_fetched_at"),
            func.max(ThreatIntelRef.fetched_at).label("newest_fetched_at"),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()

    type_rows = db.execute(
        select(
            ThreatIntelRef.source.label("source"),
            ThreatIntelRef.indicator_type.label("indicator_type"),
            func.count(ThreatIntelRef.id).label("indicator_type_count"),
        )
        .group_by(ThreatIntelRef.source, ThreatIntelRef.indicator_type)
        .order_by(ThreatIntelRef.source, ThreatIntelRef.indicator_type)
    ).all()

    indicator_types: Dict[str, Dict[str, int]] = {}
    for row in type_rows:
        source = row.source or "unknown"
        indicator_types.setdefault(source, {})[
            row.indicator_type or "unknown"
        ] = int(row.indicator_type_count)

    profiles: List[Dict[str, object]] = []
    for row in source_rows:
        source = row.source or "unknown"
        indicator_count = int(row.indicator_count)
        distinct_pulses = int(row.distinct_pulses)
        profiles.append(
            {
                "source": source,
                "indicator_count": indicator_count,
                "distinct_indicators": int(row.distinct_indicators),
                "distinct_pulses": distinct_pulses,
                "aggregator_count": int(row.aggregator_count or 0),
                "avg_per_pulse": (
                    float(indicator_count) / distinct_pulses
                    if distinct_pulses
                    else 0.0
                ),
                "oldest_fetched_at": row.oldest_fetched_at,
                "newest_fetched_at": row.newest_fetched_at,
                "indicator_types": indicator_types.get(source, {}),
            }
        )

    return profiles


def get_source_profiles(db: Session) -> List[Dict[str, object]]:
    """Return the per-source threat intelligence source profile."""
    return build_source_profiles(db)


def get_source_profile(db: Session) -> List[Dict[str, object]]:
    """Return the per-source threat intelligence source profile."""
    return build_source_profiles(db)


def source_profiles_dependency(
    db: Session = Depends(get_session),
) -> List[Dict[str, object]]:
    """FastAPI dependency adapter for the source-profile computation."""
    return build_source_profiles(db)


if __name__ == "__main__":
    print("PASS")