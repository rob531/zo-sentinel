"""Read-date coverage computation over the real MCP tool snapshot table."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def read_date_coverage(db: Session, days: int = 14) -> Dict[str, Any]:
    """Return per-read-date server and tool counts for the requested window."""
    if days < 1:
        raise ValueError("days must be at least 1")

    cutoff = date.today() - timedelta(days=days - 1)
    rows = db.execute(
        select(
            McpToolListSnapshot.read_date,
            func.count(func.distinct(McpToolListSnapshot.server_id)),
            func.count(),
        )
        .where(McpToolListSnapshot.read_date >= cutoff)
        .group_by(McpToolListSnapshot.read_date)
        .order_by(McpToolListSnapshot.read_date)
    ).all()

    coverage = [
        {
            "read_date": read_date,
            "servers": int(servers),
            "tools": int(tools),
        }
        for read_date, servers, tools in rows
    ]
    return {"days": days, "coverage": coverage}


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    class CoverageItem(BaseModel):
        read_date: date
        servers: int
        tools: int

    class CoverageResponse(BaseModel):
        days: int
        coverage: list[CoverageItem]

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        with test_session_factory() as session:
            yield session

    today = date.today()
    with test_session_factory() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    read_date=today,
                    tool_name="tool-a",
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-b",
                    read_date=today,
                    tool_name="tool-b",
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-b",
                    read_date=today,
                    tool_name="tool-c",
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-a",
                    read_date=today - timedelta(days=1),
                    tool_name="tool-d",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get(
        "/api/tool-snapshots/read-date-coverage",
        response_model=CoverageResponse,
    )
    def coverage_endpoint(
        days: int = Query(default=14, ge=1),
        db: Session = Depends(get_session),
    ):
        return read_date_coverage(db, days)

    response = TestClient(that_app).get(
        "/api/tool-snapshots/read-date-coverage",
        params={"days": 14},
    )
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["coverage"]) == 2
    assert any(
        row["read_date"] == today.isoformat() and row["tools"] == 3
        for row in payload["coverage"]
    )
    print("PASS")