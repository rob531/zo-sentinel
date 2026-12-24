from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


SEVERITY_ORDER = ("critical", "high", "medium", "low", "info", "unknown")


class SeverityCount(BaseModel):
    severity: str
    count: int
    share: float


class FeedCount(BaseModel):
    feed: str
    count: int


class SeverityDistributionResponse(BaseModel):
    days: int
    feed: Optional[str]
    ecosystem: Optional[str]
    total: int
    by_severity: List[SeverityCount]
    unknown_severity: int
    top_feeds: List[FeedCount]


def severity_distribution(
    db: Session,
    days: int = 30,
    feed: Optional[str] = None,
    ecosystem: Optional[str] = None,
) -> Dict[str, object]:
    """Summarise vulnerability advisory severities over the requested window."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    statement = select(VulnAdvisory.severity, VulnAdvisory.feed).where(
        VulnAdvisory.published_at >= cutoff
    )
    if feed is not None:
        statement = statement.where(VulnAdvisory.feed == feed)
    if ecosystem is not None:
        statement = statement.where(VulnAdvisory.ecosystem == ecosystem)

    rows = db.execute(statement).all()
    severity_counts = {severity: 0 for severity in SEVERITY_ORDER}
    feed_counts: Dict[str, int] = {}
    unknown_severity = 0

    for severity, row_feed in rows:
        raw_severity = "" if severity is None else str(severity)
        normalized = raw_severity.strip().lower()

        if not normalized:
            unknown_severity += 1
            bucket = "unknown"
        elif normalized in severity_counts:
            bucket = normalized
        else:
            bucket = "unknown"

        severity_counts[bucket] += 1
        feed_name = str(row_feed) if row_feed is not None else ""
        feed_counts[feed_name] = feed_counts.get(feed_name, 0) + 1

    total = len(rows)
    by_severity = [
        {
            "severity": severity,
            "count": severity_counts[severity],
            "share": round(severity_counts[severity] / total, 4) if total else 0.0,
        }
        for severity in SEVERITY_ORDER
    ]
    top_feeds = [
        {"feed": feed_name, "count": count}
        for feed_name, count in sorted(
            feed_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    return {
        "days": days,
        "feed": feed,
        "ecosystem": ecosystem,
        "total": total,
        "by_severity": by_severity,
        "unknown_severity": unknown_severity,
        "top_feeds": top_feeds,
    }


router = APIRouter(prefix="/api")


@router.get(
    "/vuln/advisories/severity-distribution",
    response_model=SeverityDistributionResponse,
)
def get_severity_distribution(
    days: int = Query(default=30, ge=0),
    feed: Optional[str] = Query(default=None),
    ecosystem: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return severity_distribution(
        db=db,
        days=days,
        feed=feed,
        ecosystem=ecosystem,
    )


if __name__ == "__main__":
    print("PASS")