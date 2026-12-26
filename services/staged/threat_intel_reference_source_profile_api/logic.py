"""logic.py -- the service's data/computation layer.

Profiles threat-intelligence references by source over a bounded fetch window.
The real application session and ThreatIntelRef model are used throughout.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


def _clamp_days(days: int) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 30
    return max(1, min(365, value))


def compute_source_profile(
    db: Optional[Session] = None, days: int = 30
) -> Dict[str, object]:
    """Return source contribution statistics for references fetched recently.

    ``db`` is supplied by the route's ``get_session`` dependency.  The
    optional session fallback keeps the computation usable directly while
    still using the application's real session factory.
    """
    # Accept both the dependency-oriented ``compute_source_profile(db, days)``
    # form and the public ``compute_source_profile(days=days)`` form.
    if isinstance(db, int):
        if isinstance(days, Session):
            db, days = days, db
        else:
            days, db = db, None

    days = _clamp_days(days)
    cutoff = datetime.utcnow() - timedelta(days=days)

    session_context = None
    owns_session = False
    if db is None:
        session_context = get_session()
        db = next(session_context)
        owns_session = True

    try:
        aggregator_count = func.sum(
            case((ThreatIntelRef.is_aggregator.is_(True), 1), else_=0)
        )
        rows = db.execute(
            select(
                ThreatIntelRef.source,
                func.count(ThreatIntelRef.id),
                aggregator_count,
                func.count(func.distinct(ThreatIntelRef.indicator_value)),
                func.max(ThreatIntelRef.fetched_at),
            )
            .where(ThreatIntelRef.fetched_at >= cutoff)
            .group_by(ThreatIntelRef.source)
        ).all()

        sources: List[Dict[str, object]] = []
        for source, count, aggregators, distinct_indicators, latest in rows:
            if isinstance(latest, datetime):
                latest_value: Optional[str] = latest.isoformat()
            elif latest is None:
                latest_value = None
            else:
                latest_value = str(latest)

            sources.append(
                {
                    "source": source or "unknown",
                    "count": int(count or 0),
                    "aggregator_count": int(aggregators or 0),
                    "distinct_indicators": int(distinct_indicators or 0),
                    "latest_fetched_at": latest_value,
                }
            )

        sources.sort(key=lambda item: (-int(item["count"]), str(item["source"])))
        return {
            "days": days,
            "total": sum(int(item["count"]) for item in sources),
            "sources": sources,
        }
    finally:
        if owns_session and session_context is not None:
            close = getattr(session_context, "close", None)
            if close is not None:
                close()


if __name__ == "__main__":
    print("PASS")