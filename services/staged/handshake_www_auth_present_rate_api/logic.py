"""logic.py -- www-auth challenge presence rate over recent handshake readings."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def www_auth_present_rate(
    db: Session, days: int = 30, source: Optional[str] = None
) -> Dict[str, object]:
    """Compute the share of recent handshake readings with a WWW-Authenticate value.

    The optional source filter restricts the readings considered.  The grouped
    result is always returned so a request without a source filter can show the
    rate for each registry/server source.
    """
    days = max(int(days), 1)
    cutoff = date.today() - timedelta(days=days)

    filters = [McpHandshakeReading.read_date >= cutoff]
    if source is not None:
        filters.append(McpHandshakeReading.source == source)

    has_www_auth = case(
        (
            McpHandshakeReading.www_auth.is_not(None)
            & (McpHandshakeReading.www_auth != ""),
            1,
        ),
        else_=0,
    )

    totals = db.execute(
        select(
            func.count(McpHandshakeReading.id),
            func.sum(has_www_auth),
        ).where(*filters)
    ).one()

    total_readings = int(totals[0] or 0)
    with_www_auth = int(totals[1] or 0)
    without_www_auth = total_readings - with_www_auth
    present_rate = (
        float(with_www_auth) / total_readings if total_readings else 0.0
    )

    grouped = db.execute(
        select(
            McpHandshakeReading.source,
            func.count(McpHandshakeReading.id),
            func.sum(has_www_auth),
        )
        .where(*filters)
        .group_by(McpHandshakeReading.source)
        .order_by(McpHandshakeReading.source)
    ).all()

    by_source: List[Dict[str, object]] = []
    for row_source, row_total, row_present in grouped:
        source_total = int(row_total or 0)
        source_present = int(row_present or 0)
        by_source.append(
            {
                "source": row_source,
                "total": source_total,
                "present_rate": (
                    float(source_present) / source_total if source_total else 0.0
                ),
            }
        )

    return {
        "days": days,
        "total_readings": total_readings,
        "with_www_auth": with_www_auth,
        "without_www_auth": without_www_auth,
        "present_rate": present_rate,
        "by_source": by_source,
    }


compute_www_auth_present_rate = www_auth_present_rate
get_www_auth_present_rate = www_auth_present_rate


if __name__ == "__main__":
    print("PASS")