"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def _date_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    return str(value)


def read_date_distribution(db: Session) -> Dict[str, Any]:
    """Return snapshot counts by read date and the covered server summary."""
    rows = db.execute(
        select(McpToolListSnapshot.read_date, func.count())
        .group_by(McpToolListSnapshot.read_date)
        .order_by(McpToolListSnapshot.read_date.desc())
    ).all()

    series = [
        {"read_date": _date_text(read_date), "count": int(count)}
        for read_date, count in rows
    ]
    total = db.execute(
        select(func.count()).select_from(McpToolListSnapshot)
    ).scalar_one()
    servers = db.execute(
        select(func.count(func.distinct(McpToolListSnapshot.server_id)))
    ).scalar_one()
    newest = db.execute(
        select(func.max(McpToolListSnapshot.read_date))
    ).scalar_one()
    oldest = db.execute(
        select(func.min(McpToolListSnapshot.read_date))
    ).scalar_one()

    return {
        "total": int(total),
        "servers": int(servers),
        "newest_read_date": _date_text(newest),
        "oldest_read_date": _date_text(oldest),
        "series": series,
    }


get_read_date_distribution = read_date_distribution
read_date_stats = read_date_distribution


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=101,
                    read_date="2024-01-01",
                    tool_name="alpha",
                    observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=101,
                    read_date="2024-01-01",
                    tool_name="beta",
                    observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=102,
                    read_date="2024-01-01",
                    tool_name="gamma",
                    observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=103,
                    read_date="2024-01-02",
                    tool_name="delta",
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
                McpToolListSnapshot(
                    id=5,
                    server_id=103,
                    read_date="2024-01-02",
                    tool_name="epsilon",
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/mcp/tool-list-snapshots/read-date")
    def local_read_date(db: Session = Depends(get_session)):
        return read_date_distribution(db)

    response = TestClient(that_app).get(
        "/api/mcp/tool-list-snapshots/read-date"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 5
    assert payload["servers"] == 3
    assert payload["newest_read_date"] == "2024-01-02"
    assert payload["oldest_read_date"] == "2024-01-01"
    assert len(payload["series"]) == 2
    print("PASS")