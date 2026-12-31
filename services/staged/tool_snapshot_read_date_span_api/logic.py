"""logic.py -- the service's data/computation layer (one concern, one file).

The service reads the real MCP tool-list snapshot table through the application
SQLAlchemy session and computes the requested coverage summary without writes.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List, Optional

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


class SnapshotReadDateEntry(BaseModel):
    read_date: str
    rows: int
    servers: int
    tools: int


class SnapshotReadDateSpanResponse(BaseModel):
    days: int
    distinct_read_dates: int
    first_read_date: Optional[str]
    last_read_date: Optional[str]
    span_days: Optional[int]
    per_date: List[SnapshotReadDateEntry]


def _date_text(value: object) -> str:
    """Return a stable ISO date representation for a read_date value."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _calendar_date(value: str) -> Optional[date]:
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


def snapshot_read_date_span(db: Session, days: int = 30) -> Dict[str, object]:
    """Summarise tool-list snapshot coverage over the most recent N read dates.

    The read-date window is selected in Python after retrieving the distinct
    read_date values, keeping the query portable between PostgreSQL and SQLite.
    """
    if days < 1:
        raise ValueError("days must be at least 1")

    distinct_values = list(
        db.execute(select(McpToolListSnapshot.read_date).distinct()).scalars().all()
    )
    date_values = {_date_text(value): value for value in distinct_values}
    ordered_dates = sorted(date_values)

    selected_dates = ordered_dates[-days:]
    if not selected_dates:
        return {
            "days": days,
            "distinct_read_dates": 0,
            "first_read_date": None,
            "last_read_date": None,
            "span_days": None,
            "per_date": [],
        }

    selected_values = [date_values[read_date] for read_date in selected_dates]
    aggregate_rows = db.execute(
        select(
            McpToolListSnapshot.read_date,
            func.count(),
            func.count(func.distinct(McpToolListSnapshot.server_id)),
            func.count(func.distinct(McpToolListSnapshot.tool_name)),
        )
        .where(McpToolListSnapshot.read_date.in_(selected_values))
        .group_by(McpToolListSnapshot.read_date)
    ).all()

    aggregates: Dict[str, Dict[str, int]] = {}
    for read_date, row_count, server_count, tool_count in aggregate_rows:
        aggregates[_date_text(read_date)] = {
            "rows": int(row_count),
            "servers": int(server_count),
            "tools": int(tool_count),
        }

    per_date = [
        {
            "read_date": read_date,
            **aggregates.get(
                read_date,
                {"rows": 0, "servers": 0, "tools": 0},
            ),
        }
        for read_date in selected_dates
    ]

    first_read_date = selected_dates[0]
    last_read_date = selected_dates[-1]
    first_calendar = _calendar_date(first_read_date)
    last_calendar = _calendar_date(last_read_date)
    span_days = (
        (last_calendar - first_calendar).days
        if first_calendar is not None and last_calendar is not None
        else None
    )

    return {
        "days": days,
        "distinct_read_dates": len(selected_dates),
        "first_read_date": first_read_date,
        "last_read_date": last_read_date,
        "span_days": span_days,
        "per_date": per_date,
    }


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as test_db:
        test_db.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-1",
                    read_date="2025-01-01",
                    tool_name="tool-a",
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-2",
                    read_date="2025-01-01",
                    tool_name="tool-b",
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-1",
                    read_date="2025-01-02",
                    tool_name="tool-c",
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-1",
                    read_date="2025-01-03",
                    tool_name="tool-d",
                ),
                McpToolListSnapshot(
                    id=5,
                    server_id="server-1",
                    read_date="2025-01-03",
                    tool_name="tool-e",
                ),
            ]
        )
        test_db.commit()

        test_app = FastAPI()

        @test_app.get(
            "/api/tools/snapshot-read-date-span",
            response_model=SnapshotReadDateSpanResponse,
        )
        def read_date_span(db: Session = Depends(get_session)):
            return snapshot_read_date_span(db)

        test_app.dependency_overrides[get_session] = lambda: test_db
        response = TestClient(test_app).get(
            "/api/tools/snapshot-read-date-span"
        )
        payload = response.json()
        assert response.status_code == 200
        assert payload["distinct_read_dates"] == 3
        assert payload["first_read_date"] == "2025-01-01"
        assert payload["last_read_date"] == "2025-01-03"
        assert payload["per_date"][-1]["tools"] == 2
        assert payload["per_date"][-1]["servers"] == 1

    print("PASS")