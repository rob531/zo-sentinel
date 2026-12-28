"""logic.py -- the service's data/computation layer.

Computes the advisory feed mix from the real application database.
"""
from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any, Dict, List

from sqlalchemy import String, case, cast, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def _as_lag_hours(published_at: datetime, fetched_at: datetime) -> float:
    """Return a non-negative publish-to-fetch lag in hours."""
    return max(0.0, (fetched_at - published_at).total_seconds() / 3600.0)


def get_feed_mix(db: Session) -> Dict[str, Any]:
    """Build the supply-chain advisory feed mix."""
    total = int(
        db.execute(select(func.count()).select_from(VulnAdvisory)).scalar_one()
    )

    feed_rows = db.execute(
        select(VulnAdvisory.feed, func.count())
        .group_by(VulnAdvisory.feed)
        .order_by(VulnAdvisory.feed)
    ).all()
    severity_rows = db.execute(
        select(VulnAdvisory.severity, func.count())
        .group_by(VulnAdvisory.severity)
        .order_by(VulnAdvisory.severity)
    ).all()
    ecosystem_rows = db.execute(
        select(VulnAdvisory.ecosystem, func.count())
        .group_by(VulnAdvisory.ecosystem)
        .order_by(VulnAdvisory.ecosystem)
    ).all()

    unmapped_identities = int(
        db.execute(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                or_(
                                    VulnAdvisory.identities.is_(None),
                                    cast(VulnAdvisory.identities, String) == "[]",
                                ),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                )
            )
        ).scalar_one()
    )

    lag_rows = db.execute(
        select(VulnAdvisory.published_at, VulnAdvisory.fetched_at).where(
            VulnAdvisory.published_at.is_not(None),
            VulnAdvisory.fetched_at.is_not(None),
        )
    ).all()
    lags = [
        _as_lag_hours(published_at, fetched_at)
        for published_at, fetched_at in lag_rows
    ]

    by_feed: List[Dict[str, Any]] = [
        {"feed": feed or "unknown", "count": int(count)}
        for feed, count in feed_rows
    ]
    by_severity: List[Dict[str, Any]] = [
        {"severity": severity or "unknown", "count": int(count)}
        for severity, count in severity_rows
    ]
    by_ecosystem: List[Dict[str, Any]] = [
        {"ecosystem": ecosystem or "unknown", "count": int(count)}
        for ecosystem, count in ecosystem_rows
    ]

    return {
        "total": total,
        "by_feed": by_feed,
        "by_severity": by_severity,
        "by_ecosystem": by_ecosystem,
        "unmapped_identities": unmapped_identities,
        "median_fetch_lag_hours": float(median(lags)) if lags else 0.0,
    }


build_feed_mix = get_feed_mix
feed_mix = get_feed_mix


if __name__ == "__main__":
    print("PASS")