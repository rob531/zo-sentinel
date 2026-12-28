"""logic.py -- daily churn computation for MCP tool-list snapshots."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


router = APIRouter()


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _clamp_days(days: int) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 14
    return max(1, min(90, value))


def compute_daily_churn(db: Session, days: int = 14) -> Dict[str, Any]:
    """Compute daily tool-surface churn from the real snapshot table."""
    window_days = _clamp_days(days)

    latest = db.execute(
        select(func.max(McpToolListSnapshot.read_date))
    ).scalar()
    end_date = _as_date(latest) if latest is not None else date.today()
    start_date = end_date - timedelta(days=window_days - 1)

    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.tool_sha256,
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.observed_at,
        )
        .where(
            McpToolListSnapshot.read_date >= start_date,
            McpToolListSnapshot.read_date <= end_date,
        )
        .order_by(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.observed_at,
        )
    ).all()

    by_date: Dict[date, List[Tuple[Any, Any, Any]]] = {}
    for server_id, tool_name, tool_sha256, read_date, _observed_at in rows:
        day = _as_date(read_date)
        by_date.setdefault(day, []).append((server_id, tool_name, tool_sha256))

    series: List[Dict[str, Any]] = []
    previous: Dict[Tuple[Any, Any], Any] = {}
    changed_total = 0
    servers_touched = set()

    for day in sorted(by_date):
        current_rows = by_date[day]
        current: Dict[Tuple[Any, Any], Any] = {}
        for server_id, tool_name, tool_sha256 in current_rows:
            current[(server_id, tool_name)] = tool_sha256

        added = sum(1 for key in current if key not in previous)
        removed = sum(1 for key in previous if key not in current)
        changed = sum(
            1
            for key in current
            if key in previous and current[key] != previous[key]
        )

        day_servers = {
            server_id
            for server_id, _tool_name, _tool_sha256 in current_rows
            if server_id is not None
        }
        churn_servers = {
            server_id
            for (server_id, _tool_name), _sha in current.items()
            if server_id is not None
            and (
                (server_id, _tool_name) not in previous
                or previous[(server_id, _tool_name)] != current[(server_id, _tool_name)]
            )
        }
        churn_servers.update(
            server_id
            for (server_id, _tool_name), _sha in previous.items()
            if server_id is not None and (server_id, _tool_name) not in current
        )
        servers_touched.update(churn_servers)
        changed_total += changed

        series.append(
            {
                "date": day.isoformat(),
                "tool_rows": len(current_rows),
                "servers": len(day_servers),
                "distinct_sha": len(
                    {
                        tool_sha256
                        for _server_id, _tool_name, tool_sha256 in current_rows
                        if tool_sha256 is not None
                    }
                ),
                "added_tools": added,
                "removed_tools": removed,
                "changed_tools": changed,
            }
        )
        previous = current

    return {
        "days": window_days,
        "series": series,
        "totals": {
            "changed_tools": changed_total,
            "servers_touched": len(servers_touched),
        },
    }


def build_daily_churn(db: Session, days: int = 14) -> Dict[str, Any]:
    return compute_daily_churn(db, days)


def daily_churn(db: Session, days: int = 14) -> Dict[str, Any]:
    return compute_daily_churn(db, days)


def get_daily_churn(db: Session, days: int = 14) -> Dict[str, Any]:
    return compute_daily_churn(db, days)


@router.get("/tool-snapshots/daily-churn")
def daily_churn_endpoint(
    days: int = Query(14),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return compute_daily_churn(db, days)


if __name__ == "__main__":
    from fastapi import FastAPI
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
    session = TestingSession()

    first_day = date.today() - timedelta(days=1)
    second_day = date.today()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="server-a",
                tool_name="alpha",
                tool_sha256="old-alpha",
                read_date=first_day,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-a",
                tool_name="beta",
                tool_sha256="beta",
                read_date=first_day,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-b",
                tool_name="alpha",
                tool_sha256="alpha",
                read_date=first_day,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="server-a",
                tool_name="alpha",
                tool_sha256="new-alpha",
                read_date=second_day,
            ),
            McpToolListSnapshot(
                id=5,
                server_id="server-a",
                tool_name="beta",
                tool_sha256="beta",
                read_date=second_day,
            ),
            McpToolListSnapshot(
                id=6,
                server_id="server-b",
                tool_name="alpha",
                tool_sha256="alpha",
                read_date=second_day,
            ),
            McpToolListSnapshot(
                id=7,
                server_id="server-b",
                tool_name="gamma",
                tool_sha256="gamma",
                read_date=second_day,
            ),
        ]
    )
    session.commit()

    that_app = FastAPI()
    that_app.include_router(router, prefix="/api")
    that_app.dependency_overrides[get_session] = lambda: session

    response = TestClient(that_app).get("/api/tool-snapshots/daily-churn?days=14")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["series"]) == 2
    assert payload["series"][1]["changed_tools"] == 1
    assert payload["series"][1]["added_tools"] == 1
    print("PASS")