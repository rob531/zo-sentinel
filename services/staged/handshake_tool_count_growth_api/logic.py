"""Logic for the handshake tool-count growth API."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading, McpServerRegistry


class ToolCountGrowthReading(BaseModel):
    observed_at: datetime
    tool_count: Optional[int]


class ToolCountGrowthSeries(BaseModel):
    server_id: str
    name: Optional[str]
    first_tool_count: Optional[int]
    last_tool_count: Optional[int]
    delta: Optional[int]
    readings: List[ToolCountGrowthReading]


class ToolCountGrowthResponse(BaseModel):
    days: int
    series: List[ToolCountGrowthSeries]


def get_tool_count_growth(
    db: Session,
    server_id: Optional[str] = None,
    days: int = 30,
) -> Dict[str, Any]:
    """Return tool-count readings and growth for each server in the period."""
    if days < 0:
        raise ValueError("days must be non-negative")

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    query = (
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.server_name,
            McpServerRegistry.name,
            McpHandshakeReading.observed_at,
            McpHandshakeReading.tool_count,
        )
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpHandshakeReading.server_id,
        )
        .where(McpHandshakeReading.observed_at >= cutoff)
        .order_by(
            McpHandshakeReading.server_id,
            McpHandshakeReading.observed_at,
        )
    )
    if server_id is not None:
        query = query.where(McpHandshakeReading.server_id == server_id)

    rows = db.execute(query).all()
    grouped: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        entry = grouped.setdefault(
            row.server_id,
            {
                "server_id": row.server_id,
                "name": None,
                "first_tool_count": None,
                "last_tool_count": None,
                "delta": None,
                "readings": [],
            },
        )
        if entry["name"] is None:
            entry["name"] = row.name or row.server_name
        entry["readings"].append(
            ToolCountGrowthReading(
                observed_at=row.observed_at,
                tool_count=row.tool_count,
            )
        )
        if row.tool_count is not None:
            if entry["first_tool_count"] is None:
                entry["first_tool_count"] = int(row.tool_count)
            entry["last_tool_count"] = int(row.tool_count)

    series = []
    for entry in grouped.values():
        first = entry["first_tool_count"]
        last = entry["last_tool_count"]
        entry["delta"] = None if first is None or last is None else last - first
        series.append(ToolCountGrowthSeries(**entry))

    return {"days": days, "series": series}


tool_count_growth = get_tool_count_growth


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    session = Session(engine)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session.add_all(
        [
            McpServerRegistry(server_id="growing", name="Growing Server"),
            McpServerRegistry(server_id="flat", name="Flat Server"),
            McpServerRegistry(server_id="single", name="Single Server"),
            McpHandshakeReading(
                server_id="growing",
                read_date=now - timedelta(days=2),
                observed_at=now - timedelta(days=2),
                tool_count=3,
            ),
            McpHandshakeReading(
                server_id="growing",
                read_date=now - timedelta(days=1),
                observed_at=now - timedelta(days=1),
                tool_count=5,
            ),
            McpHandshakeReading(
                server_id="flat",
                read_date=now - timedelta(days=2),
                observed_at=now - timedelta(days=2),
                tool_count=4,
            ),
            McpHandshakeReading(
                server_id="flat",
                read_date=now - timedelta(days=1),
                observed_at=now - timedelta(days=1),
                tool_count=4,
            ),
            McpHandshakeReading(
                server_id="single",
                read_date=now - timedelta(days=1),
                observed_at=now - timedelta(days=1),
                tool_count=2,
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()

    def override_get_session() -> Session:
        return session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/tool-count-growth", response_model=ToolCountGrowthResponse)
    def endpoint(
        server_id: Optional[str] = None,
        days: int = 30,
        db: Session = Depends(get_session),
    ) -> ToolCountGrowthResponse:
        return ToolCountGrowthResponse(**get_tool_count_growth(db, server_id, days))

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/tool-count-growth")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["series"]) == 3
        growing = next(item for item in payload["series"] if item["server_id"] == "growing")
        assert growing["delta"] == 2

    session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()