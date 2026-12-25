"""Data and computation layer for snapshot coverage reporting."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _as_iso(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def snapshot_coverage(db: Session, days: int) -> Dict[str, Any]:
    """Return recent snapshot coverage and stale-server counts."""
    window_days = max(1, min(int(days), 90))

    selected_dates = list(
        db.execute(
            select(McpToolListSnapshot.read_date)
            .distinct()
            .order_by(McpToolListSnapshot.read_date.desc())
            .limit(window_days)
        ).scalars()
    )

    summary_rows = []
    if selected_dates:
        summary_rows = db.execute(
            select(
                McpToolListSnapshot.read_date,
                func.count(func.distinct(McpToolListSnapshot.server_id)),
                func.count(func.distinct(McpToolListSnapshot.tool_name)),
                func.count(),
            )
            .where(McpToolListSnapshot.read_date.in_(selected_dates))
            .group_by(McpToolListSnapshot.read_date)
            .order_by(McpToolListSnapshot.read_date.desc())
        ).all()

    summaries_by_date = {
        row[0]: {
            "read_date": _as_iso(row[0]),
            "servers": int(row[1]),
            "tools": int(row[2]),
            "rows": int(row[3]),
        }
        for row in summary_rows
    }
    read_dates = [summaries_by_date[value] for value in selected_dates]

    server_latest_rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            func.max(McpToolListSnapshot.read_date),
        ).group_by(McpToolListSnapshot.server_id)
    ).all()
    servers_total = len(server_latest_rows)

    servers_stale = 0
    if selected_dates:
        window_start = min(selected_dates)
        servers_stale = sum(
            1 for _server_id, latest_date in server_latest_rows if latest_date < window_start
        )

    top_rows = []
    if selected_dates:
        top_rows = db.execute(
            select(
                McpToolListSnapshot.server_id,
                func.count(func.distinct(McpToolListSnapshot.tool_name)),
            )
            .where(McpToolListSnapshot.read_date.in_(selected_dates))
            .group_by(McpToolListSnapshot.server_id)
            .order_by(
                func.count(func.distinct(McpToolListSnapshot.tool_name)).desc(),
                McpToolListSnapshot.server_id.asc(),
            )
            .limit(10)
        ).all()

    top_servers: List[Dict[str, Any]] = [
        {"server_id": str(server_id), "tool_count": int(tool_count)}
        for server_id, tool_count in top_rows
    ]

    return {
        "days": window_days,
        "read_dates": read_dates,
        "servers_total": servers_total,
        "servers_stale": servers_stale,
        "top_servers": top_servers,
    }


def get_snapshot_coverage(db: Session, days: int) -> Dict[str, Any]:
    """Compatibility alias for the service's coverage computation."""
    return snapshot_coverage(db, days)


if __name__ == "__main__":
    from datetime import datetime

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
    McpToolListSnapshot.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    read_date=date(2025, 1, 1),
                    tool_name="alpha",
                    observed_at=datetime(2025, 1, 1),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-a",
                    read_date=date(2025, 1, 2),
                    tool_name="beta",
                    observed_at=datetime(2025, 1, 2),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-b",
                    read_date=date(2025, 1, 1),
                    tool_name="gamma",
                    observed_at=datetime(2025, 1, 1),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-b",
                    read_date=date(2025, 1, 2),
                    tool_name="delta",
                    observed_at=datetime(2025, 1, 2),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/tools/snapshot-coverage")
    def snapshot_coverage_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return snapshot_coverage(db, days)

    response = TestClient(test_app).get(
        "/api/tools/snapshot-coverage", params={"days": 2}
    )
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["read_dates"]) == 2
    assert payload["servers_total"] == 2
    assert any(item["tools"] == 2 for item in payload["read_dates"])
    print("PASS")