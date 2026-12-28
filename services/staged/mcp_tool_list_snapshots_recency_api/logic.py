"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real app models through the app database session and computes
recency buckets for MCP tool-list observations without performing writes.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, Mapping, Optional

from sqlalchemy import inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpToolListSnapshot

BUCKETS = ("<=1d", "1-7d", "7-30d", "30-90d", ">90d")


def normalize_days(days: int) -> int:
    """Clamp the requested reporting window to the supported range."""
    return max(1, min(365, int(days)))


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _bucket_for(age: timedelta) -> str:
    if age <= timedelta(days=1):
        return "<=1d"
    if age <= timedelta(days=7):
        return "1-7d"
    if age <= timedelta(days=30):
        return "7-30d"
    if age <= timedelta(days=90):
        return "30-90d"
    return ">90d"


def _registry_labels(db: Session) -> Mapping[str, Optional[str]]:
    """Load server labels when the registry table is available."""
    try:
        bind = db.get_bind()
        if bind is None or not inspect(bind).has_table(McpServerRegistry.__tablename__):
            return {}
        rows = db.execute(
            select(McpServerRegistry.server_id, McpServerRegistry.name)
        ).all()
    except SQLAlchemyError:
        db.rollback()
        return {}
    return {str(server_id): name for server_id, name in rows}


def get_tool_snapshot_recency(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
) -> Dict[str, object]:
    """Return tool-list observation counts grouped by source and age bucket."""
    requested_days = normalize_days(days)
    now = _utc_now()

    statement = select(
        McpToolListSnapshot.id,
        McpToolListSnapshot.server_id,
        McpToolListSnapshot.tool_name,
        McpToolListSnapshot.source,
        McpToolListSnapshot.observed_at,
        McpToolListSnapshot.read_date,
    )
    if source is not None:
        statement = statement.where(McpToolListSnapshot.source == source)

    rows = db.execute(statement).all()
    registry_labels = _registry_labels(db)

    grouped: Dict[str, Dict[str, object]] = {}
    all_servers = set()

    for _id, server_id, _tool_name, row_source, observed_at, _read_date in rows:
        source_name = row_source if row_source is not None else "unknown"
        server_key = str(server_id)
        all_servers.add(server_key)

        if source_name not in grouped:
            grouped[source_name] = {
                "source": source_name,
                "total": 0,
                "distinct_servers": set(),
                "buckets": {bucket: 0 for bucket in BUCKETS},
            }

        bucket = _bucket_for(now - _as_utc(observed_at))
        entry = grouped[source_name]
        entry["total"] = int(entry["total"]) + 1
        entry["buckets"][bucket] += 1
        entry["distinct_servers"].add(server_key)

    by_source = []
    for source_name in sorted(grouped):
        entry = grouped[source_name]
        by_source.append(
            {
                "source": source_name,
                "total": int(entry["total"]),
                "distinct_servers": len(entry["distinct_servers"]),
                "buckets": dict(entry["buckets"]),
            }
        )

    return {
        "days": requested_days,
        "buckets": list(BUCKETS),
        "by_source": by_source,
        "total_rows": len(rows),
        "distinct_servers": len(all_servers),
        "as_of": now.isoformat(),
    }


def get_recency(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
) -> Dict[str, object]:
    """Compatibility entry point for the staged router."""
    return get_tool_snapshot_recency(db, days=days, source=source)


def get_recency_report(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
) -> Dict[str, object]:
    """Compatibility entry point for direct contract exercises."""
    return get_tool_snapshot_recency(db, days=days, source=source)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    tool_name="tool-a",
                    source="alpha",
                    observed_at=now - timedelta(days=0),
                    read_date=now.date(),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-a",
                    tool_name="tool-b",
                    source="alpha",
                    observed_at=now - timedelta(days=3),
                    read_date=now.date(),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-b",
                    tool_name="tool-c",
                    source="beta",
                    observed_at=now - timedelta(days=10),
                    read_date=now.date(),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-c",
                    tool_name="tool-d",
                    source="beta",
                    observed_at=now - timedelta(days=40),
                    read_date=now.date(),
                ),
            ]
        )
        session.add_all(
            [
                McpServerRegistry(server_id="server-a", name="Server A"),
                McpServerRegistry(server_id="server-b", name="Server B"),
                McpServerRegistry(server_id="server-c", name="Server C"),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/mcp/tool-snapshots/recency")
    def tool_snapshot_recency(
        days: int = 30,
        source: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return get_tool_snapshot_recency(db, days=days, source=source)

    response = TestClient(test_app).get("/api/mcp/tool-snapshots/recency")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload["by_source"][0]["buckets"]) == set(BUCKETS)
    assert payload["by_source"][0]["buckets"]["<=1d"] == 1
    assert payload["total_rows"] == 4
    print("PASS")