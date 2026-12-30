"""logic.py -- the service's data/computation layer (one concern, one file).

The API compares consecutive MCP tool-list snapshots per server and reports
tools that were added or removed between the two newest snapshots.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


Snapshot = Dict[str, Any]


def _normalise_days(days: int) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 30
    return max(1, min(365, value))


def _snapshot_key(row: McpToolListSnapshot) -> Tuple[Any, Any]:
    """Return the server and collection-day identity for a snapshot row."""
    return (row.server_id, row.read_date)


def _snapshot_observed_at(rows: Iterable[McpToolListSnapshot]) -> Optional[datetime]:
    values = [row.observed_at for row in rows if row.observed_at is not None]
    if not values:
        return None
    return max(values)


def _tool_hash(row: McpToolListSnapshot) -> Optional[str]:
    value = row.tool_sha256
    return str(value) if value is not None else None


def list_tool_renames(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return tools added or removed between consecutive recent snapshots."""
    days = _normalise_days(days)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    rows = list(
        db.execute(
            select(McpToolListSnapshot)
            .where(McpToolListSnapshot.observed_at >= cutoff)
            .order_by(
                McpToolListSnapshot.server_id,
                McpToolListSnapshot.read_date,
                McpToolListSnapshot.observed_at,
                McpToolListSnapshot.id,
            )
        ).scalars()
    )

    grouped: Dict[Tuple[Any, Any], List[McpToolListSnapshot]] = defaultdict(list)
    for row in rows:
        grouped[_snapshot_key(row)].append(row)

    snapshots_by_server: Dict[Any, List[Snapshot]] = defaultdict(list)
    for (server_id, _), snapshot_rows in grouped.items():
        tools: Dict[str, Optional[str]] = {}
        for row in snapshot_rows:
            tools[row.tool_name] = _tool_hash(row)
        snapshots_by_server[server_id].append(
            {
                "tools": tools,
                "observed_at": _snapshot_observed_at(snapshot_rows),
            }
        )

    renames: List[Dict[str, Any]] = []
    for server_id, snapshots in snapshots_by_server.items():
        snapshots.sort(
            key=lambda snapshot: (
                snapshot["observed_at"] is not None,
                snapshot["observed_at"] or datetime.min.replace(tzinfo=timezone.utc),
            )
        )
        if len(snapshots) < 2:
            continue

        previous = snapshots[-2]
        current = snapshots[-1]
        previous_tools = previous["tools"]
        current_tools = current["tools"]
        observed_at = current["observed_at"]

        for tool_name in sorted(set(previous_tools) - set(current_tools)):
            renames.append(
                {
                    "server_id": server_id,
                    "tool_name": tool_name,
                    "change": "removed",
                    "prev_tool_sha256": previous_tools.get(tool_name),
                    "curr_tool_sha256": None,
                    "observed_at": observed_at,
                }
            )

        for tool_name in sorted(set(current_tools) - set(previous_tools)):
            renames.append(
                {
                    "server_id": server_id,
                    "tool_name": tool_name,
                    "change": "added",
                    "prev_tool_sha256": None,
                    "curr_tool_sha256": current_tools.get(tool_name),
                    "observed_at": observed_at,
                }
            )

    return {"days": days, "renames": renames, "total": len(renames)}


def detect_tool_renames(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for callers using the detection naming."""
    return list_tool_renames(db, days)


def get_tool_renames(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for callers using the getter naming."""
    return list_tool_renames(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    base = datetime.now(timezone.utc).replace(microsecond=0)
    with TestingSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    read_date=base - timedelta(days=2),
                    tool_name="old_tool",
                    tool_sha256="old-hash",
                    observed_at=base - timedelta(days=2),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-a",
                    read_date=base - timedelta(days=1),
                    tool_name="new_tool",
                    tool_sha256="new-hash",
                    observed_at=base - timedelta(days=1),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-b",
                    read_date=base,
                    tool_name="other_tool",
                    observed_at=base,
                ),
            ]
        )
        session.commit()

        def override_session():
            with TestingSession() as session:
                yield session

        test_app = FastAPI()
        test_app.dependency_overrides[get_session] = override_session

        @test_app.get("/api/tools/renames")
        def tool_renames(session: Session = Depends(get_session)):
            return list_tool_renames(session, 30)

        from fastapi.testclient import TestClient

        response = TestClient(test_app).get("/api/tools/renames?days=30")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 2
        assert any(
            item["tool_name"] == "old_tool" and item["change"] == "removed"
            for item in payload["renames"]
        )
        assert any(
            item["tool_name"] == "new_tool" and item["change"] == "added"
            for item in payload["renames"]
        )

    print("PASS")