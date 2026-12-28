"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ThreatIntelRef


def get_aggregator_mix(db: Session) -> Dict[str, Any]:
    """Compute the split of aggregator and direct threat-intelligence refs."""
    rows = db.execute(
        select(
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.is_aggregator,
            func.count(ThreatIntelRef.id).label("total"),
        )
        .group_by(
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.is_aggregator,
        )
        .order_by(ThreatIntelRef.indicator_type)
    ).all()

    total_refs = 0
    aggregator_count = 0
    indicator_totals: Dict[str, Dict[str, int]] = {}

    for indicator_type, is_aggregator, total in rows:
        count = int(total)
        total_refs += count

        if is_aggregator:
            aggregator_count += count

        key = indicator_type or "unknown"
        bucket = indicator_totals.setdefault(
            key,
            {"total": 0, "aggregator": 0, "direct": 0},
        )
        bucket["total"] += count
        if is_aggregator:
            bucket["aggregator"] += count
        else:
            bucket["direct"] += count

    source_rows = db.execute(
        select(
            ThreatIntelRef.source,
            func.count(ThreatIntelRef.id).label("total"),
        )
        .group_by(ThreatIntelRef.source)
        .order_by(ThreatIntelRef.source)
    ).all()

    by_source: List[Dict[str, Any]] = [
        {"source": source, "total": int(total)}
        for source, total in source_rows
    ]

    by_indicator_type: List[Dict[str, Any]] = [
        {
            "indicator_type": indicator_type,
            "total": values["total"],
            "aggregator": values["aggregator"],
            "direct": values["direct"],
        }
        for indicator_type, values in indicator_totals.items()
    ]

    direct_count = total_refs - aggregator_count
    aggregator_ratio = aggregator_count / total_refs if total_refs else 0.0

    return {
        "total_refs": total_refs,
        "aggregator_count": aggregator_count,
        "direct_count": direct_count,
        "aggregator_ratio": aggregator_ratio,
        "by_indicator_type": by_indicator_type,
        "by_source": by_source,
    }


aggregator_mix = get_aggregator_mix
build_aggregator_mix = get_aggregator_mix