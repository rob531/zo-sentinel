"""Logic for perspective event creation recency."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Any, Dict, Iterable, List, Tuple

from fastapi import Depends
from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


SessionDependency = Annotated[Session, Depends(get_session)]

RecencyRow = Tuple[date, str, int]


def _iso_date(value: Any) -> str:
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


def _aggregate_rows(rows: Iterable[RecencyRow], days: int) -> Dict[str, Any]:
    by_change_type: Dict[str, int] = {}
    by_day: Dict[str, int] = {}

    for event_date, change_type, count in rows:
        day = _iso_date(event_date)
        by_day[day] = by_day.get(day, 0) + int(count)
        by_change_type[change_type] = by_change_type.get(change_type, 0) + int(count)

    return {
        "days": int(days),
        "total_in_window": sum(by_day.values()),
        "by_change_type": [
            {"change_type": change_type, "count": count}
            for change_type, count in sorted(by_change_type.items())
        ],
        "by_day": [
            {"date": day, "count": count}
            for day, count in sorted(by_day.items())
        ],
    }


def perspective_event_created_recency(db: SessionDependency, days: int) -> Dict[str, Any]:
    """Count perspective events created during the preceding ``days`` days."""
    if days <= 0:
        raise ValueError("days must be greater than zero")

    rows = db.execute(
        select(
            cast(PerspectiveEvent.created_at, Date).label("event_date"),
            PerspectiveEvent.change_type,
            func.count(PerspectiveEvent.id).label("event_count"),
        )
        .where(PerspectiveEvent.created_at >= func.now() - timedelta(days=days))
        .group_by(
            cast(PerspectiveEvent.created_at, Date),
            PerspectiveEvent.change_type,
        )
        .order_by(cast(PerspectiveEvent.created_at, Date))
    ).all()

    return _aggregate_rows(
        ((row.event_date, row.change_type, row.event_count) for row in rows),
        days,
    )


def get_created_recency(db: SessionDependency, days: int) -> Dict[str, Any]:
    return perspective_event_created_recency(db, days)


def get_event_created_recency(db: SessionDependency, days: int) -> Dict[str, Any]:
    return perspective_event_created_recency(db, days)


def event_created_recency(db: SessionDependency, days: int) -> Dict[str, Any]:
    return perspective_event_created_recency(db, days)


def _self_test() -> None:
    rows: List[RecencyRow] = [
        (date(2025, 1, 1), "tier_change", 2),
        (date(2025, 1, 2), "tier_change", 1),
        (date(2025, 1, 3), "flagged", 2),
    ]
    result = _aggregate_rows(rows, 30)
    assert result["total_in_window"] == 5
    assert len(result["by_day"]) == 3
    assert sum(item["count"] for item in result["by_change_type"]) == 5
    print("PASS")


if __name__ == "__main__":
    _self_test()