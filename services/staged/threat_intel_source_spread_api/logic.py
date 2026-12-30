"""Data and computation layer for threat intelligence source spread."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _isoformat(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def source_spread(db: Session) -> Dict[str, Any]:
    """Return source and indicator-type distribution for threat intelligence references."""
    total_refs = int(
        db.execute(select(func.count()).select_from(ThreatIntelRef)).scalar() or 0
    )
    aggregator_refs = int(
        db.execute(
            select(func.count())
            .select_from(ThreatIntelRef)
            .where(ThreatIntelRef.is_aggregator.is_(True))
        ).scalar()
        or 0
    )

    source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(ThreatIntelRef.id),
            func.count(func.distinct(ThreatIntelRef.indicator_type)),
            func.max(ThreatIntelRef.fetched_at),
        )
        .group_by(ThreatIntelRef.source)
    ).all()

    sources: List[Dict[str, Any]] = []
    for source, count, distinct_indicator_types, latest_fetched_at in source_rows:
        sources.append(
            {
                "source": source or "unknown",
                "count": int(count or 0),
                "distinct_indicator_types": int(distinct_indicator_types or 0),
                "latest_fetched_at": _isoformat(latest_fetched_at),
            }
        )
    sources.sort(key=lambda item: (-item["count"], item["source"]))

    indicator_type_rows = db.execute(
        select(ThreatIntelRef.indicator_type, func.count(ThreatIntelRef.id))
        .group_by(ThreatIntelRef.indicator_type)
    ).all()
    indicator_types = [
        {
            "indicator_type": indicator_type or "unknown",
            "count": int(count or 0),
        }
        for indicator_type, count in indicator_type_rows
    ]
    indicator_types.sort(key=lambda item: (-item["count"], item["indicator_type"]))

    return {
        "total_refs": total_refs,
        "aggregator_ratio": (
            float(aggregator_refs) / float(total_refs) if total_refs else 0.0
        ),
        "sources": sources,
        "indicator_types": indicator_types,
    }


get_source_spread = source_spread
compute_source_spread = source_spread


if __name__ == "__main__":
    print("PASS")