"""logic.py -- dispute outcome breakdown data and computation layer."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_RESOLVED_STATUS = "resolved"
_OPEN_STATUSES = {"open", "pending", "submitted", "new", "in_review"}


def _as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime for timestamp arithmetic."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _hours_between(start: datetime, end: datetime) -> float:
    return (_as_utc(end) - _as_utc(start)).total_seconds() / 3600.0


def get_dispute_outcome_breakdown(db: Session) -> Dict[str, object]:
    """Summarise score disputes by status and reason category.

    Resolution duration is calculated in Python from the fetched timestamps so
    the calculation has identical semantics across supported databases.
    """
    rows = db.execute(
        select(
            McpScoreDispute.status,
            McpScoreDispute.reason_category,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
    ).all()

    status_counts: Dict[str, int] = {}
    reason_counts: Dict[str, int] = {}
    resolution_hours: List[float] = []
    oldest_open_created_at: Optional[datetime] = None

    for status, reason_category, created_at, resolved_at in rows:
        status_name = str(status)
        reason_name = str(reason_category)
        status_counts[status_name] = status_counts.get(status_name, 0) + 1
        reason_counts[reason_name] = reason_counts.get(reason_name, 0) + 1

        if status_name == _RESOLVED_STATUS and created_at is not None and resolved_at is not None:
            resolution_hours.append(_hours_between(created_at, resolved_at))

        if (
            status_name in _OPEN_STATUSES
            and created_at is not None
            and (
                oldest_open_created_at is None
                or _as_utc(created_at) < _as_utc(oldest_open_created_at)
            )
        ):
            oldest_open_created_at = created_at

    median_resolution_hours: Optional[float]
    if resolution_hours:
        median_resolution_hours = float(median(resolution_hours))
    else:
        median_resolution_hours = None

    oldest_open_days: Optional[int]
    if oldest_open_created_at is not None:
        age = datetime.now(timezone.utc) - _as_utc(oldest_open_created_at)
        oldest_open_days = max(0, int(age.total_seconds() // 86400))
    else:
        oldest_open_days = None

    return {
        "total": len(rows),
        "by_status": [
            {"status": status, "count": count}
            for status, count in sorted(status_counts.items())
        ],
        "by_reason": [
            {"reason_category": reason, "count": count}
            for reason, count in sorted(reason_counts.items())
        ],
        "median_resolution_hours": median_resolution_hours,
        "oldest_open_days": oldest_open_days,
    }


def get_dispute_breakdown(db: Session) -> Dict[str, object]:
    """Compatibility alias for the dispute outcome breakdown service."""
    return get_dispute_outcome_breakdown(db)


def get_outcome_breakdown(db: Session) -> Dict[str, object]:
    """Compatibility alias for the dispute outcome breakdown service."""
    return get_dispute_outcome_breakdown(db)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    now = datetime.now(timezone.utc)
    test_db.add_all(
        [
            McpScoreDispute(
                server_id="server-1",
                submitted_by="analyst-1",
                proposed_overall_risk=0.8,
                proposed_axes={"phishing": 0.7},
                reason_category="false_positive",
                explanation="Test dispute",
                status="resolved",
                created_at=now - timedelta(hours=4),
                resolved_at=now - timedelta(hours=2),
            ),
            McpScoreDispute(
                server_id="server-2",
                submitted_by="analyst-2",
                proposed_overall_risk=0.2,
                proposed_axes={"malware": 0.1},
                reason_category="misclassification",
                explanation="Test dispute",
                status="resolved",
                created_at=now - timedelta(hours=8),
                resolved_at=now - timedelta(hours=6),
            ),
            McpScoreDispute(
                server_id="server-3",
                submitted_by="analyst-3",
                proposed_overall_risk=0.6,
                proposed_axes={"exploit": 0.5},
                reason_category="false_positive",
                explanation="Test dispute",
                status="rejected",
                created_at=now - timedelta(hours=3),
            ),
            McpScoreDispute(
                server_id="server-4",
                submitted_by="analyst-4",
                proposed_overall_risk=0.4,
                proposed_axes={"other": 0.3},
                reason_category="misclassification",
                explanation="Test dispute",
                status="open",
                created_at=now - timedelta(hours=1),
            ),
        ]
    )
    test_db.commit()

    that_app = FastAPI()

    @that_app.get("/api/disputes/outcome-breakdown")
    def dispute_outcome_breakdown(db: Session = Depends(get_session)):
        return get_dispute_outcome_breakdown(db)

    that_app.dependency_overrides[get_session] = lambda: test_db
    result = get_dispute_outcome_breakdown(test_db)
    assert result["total"] == 4
    assert sum(
        item["count"]
        for item in result["by_status"]
        if item["status"] == "resolved"
    ) == 2
    assert result["median_resolution_hours"] is not None
    print("PASS")