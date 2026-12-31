from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot

try:
    from .logic import tool_drift_report
except ImportError:
    tool_drift_report = None


router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class DriftedServer(BaseModel):
    server_id: str
    handshake_tool_count: int
    observed_tool_count: int
    delta: int
    protocol_version: str | None
    read_date: date | datetime | None


class ToolDriftSummary(BaseModel):
    with_drift: int
    without_drift: int
    no_snapshot: int


class ToolDriftResponse(BaseModel):
    window_days: int | None
    servers_examined: int
    drifted: list[DriftedServer]
    summary: ToolDriftSummary


def _as_date(value: date | datetime | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    return value


def _as_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _within_window(value: datetime | None, cutoff: datetime | None) -> bool:
    if cutoff is None:
        return True
    normalized = _as_datetime(value)
    return normalized is not None and normalized >= cutoff


def _calculate_tool_drift(db: Session, days: int | None) -> ToolDriftResponse:
    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=days)
        if days is not None
        else None
    )

    handshakes = list(
        db.execute(select(McpHandshakeReading)).scalars().all()
    )
    handshakes = [
        handshake
        for handshake in handshakes
        if _within_window(handshake.observed_at, cutoff)
    ]

    latest_by_server: dict[str, McpHandshakeReading] = {}
    for handshake in handshakes:
        current = latest_by_server.get(handshake.server_id)
        if current is None:
            latest_by_server[handshake.server_id] = handshake
            continue

        current_observed = _as_datetime(current.observed_at)
        candidate_observed = _as_datetime(handshake.observed_at)
        if candidate_observed is None:
            continue
        if current_observed is None or candidate_observed > current_observed:
            latest_by_server[handshake.server_id] = handshake

    server_ids = list(latest_by_server)
    snapshots = (
        list(
            db.execute(
                select(McpToolListSnapshot).where(
                    McpToolListSnapshot.server_id.in_(server_ids)
                )
            )
            .scalars()
            .all()
        )
        if server_ids
        else []
    )

    snapshots_by_server: dict[str, list[McpToolListSnapshot]] = {}
    for snapshot in snapshots:
        snapshots_by_server.setdefault(snapshot.server_id, []).append(snapshot)

    drifted: list[DriftedServer] = []
    without_drift = 0
    no_snapshot = 0

    for server_id, handshake in sorted(latest_by_server.items()):
        handshake_date = _as_date(handshake.read_date)
        eligible = [
            snapshot
            for snapshot in snapshots_by_server.get(server_id, [])
            if handshake_date is None
            or _as_date(snapshot.read_date) is None
            or _as_date(snapshot.read_date) <= handshake_date
        ]

        if not eligible:
            no_snapshot += 1
            continue

        snapshot_dates = [
            _as_date(snapshot.read_date)
            for snapshot in eligible
            if _as_date(snapshot.read_date) is not None
        ]
        latest_snapshot_date = max(snapshot_dates) if snapshot_dates else None
        latest_snapshots = [
            snapshot
            for snapshot in eligible
            if latest_snapshot_date is None
            or _as_date(snapshot.read_date) == latest_snapshot_date
        ]

        observed_tool_count = len(
            {
                snapshot.tool_name
                for snapshot in latest_snapshots
                if snapshot.tool_name is not None
            }
        )
        handshake_tool_count = handshake.tool_count or 0

        if observed_tool_count == handshake_tool_count:
            without_drift += 1
            continue

        drifted.append(
            DriftedServer(
                server_id=server_id,
                handshake_tool_count=handshake_tool_count,
                observed_tool_count=observed_tool_count,
                delta=observed_tool_count - handshake_tool_count,
                protocol_version=handshake.protocol_version,
                read_date=handshake.read_date,
            )
        )

    return ToolDriftResponse(
        window_days=days,
        servers_examined=len(latest_by_server),
        drifted=drifted,
        summary=ToolDriftSummary(
            with_drift=len(drifted),
            without_drift=without_drift,
            no_snapshot=no_snapshot,
        ),
    )


@router.get("/tool-drift", response_model=ToolDriftResponse)
def get_tool_drift(
    db: Session = Depends(get_session),
    days: int | None = Query(default=None, ge=1),
) -> ToolDriftResponse:
    if tool_drift_report is not None:
        result: Any = tool_drift_report(db, days)
        if isinstance(result, ToolDriftResponse):
            return result
        if isinstance(result, dict):
            return ToolDriftResponse.model_validate(result)
    return _calculate_tool_drift(db, days)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    McpToolListSnapshot.__table__.create(engine)

    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    handshake_date = date.today()

    db.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id="server-drift",
                read_date=handshake_date,
                tool_count=3,
                tools_sha256="handshake-a",
                protocol_version="2024-11-05",
                observed_at=now,
            ),
            McpHandshakeReading(
                id=2,
                server_id="server-match",
                read_date=handshake_date,
                tool_count=2,
                tools_sha256="handshake-b",
                protocol_version="2024-11-05",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=1,
                server_id="server-drift",
                read_date=handshake_date,
                tool_name="alpha",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-drift",
                read_date=handshake_date,
                tool_name="beta",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-match",
                read_date=handshake_date,
                tool_name="alpha",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="server-match",
                read_date=handshake_date,
                tool_name="beta",
                observed_at=now,
            ),
        ]
    )
    db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/handshake/tool-drift")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["summary"]["with_drift"] == 1, payload
    drifted = next(
        item for item in payload["drifted"] if item["server_id"] == "server-drift"
    )
    assert drifted["observed_tool_count"] == 2, payload
    print("PASS")
    db.close()
    engine.dispose()