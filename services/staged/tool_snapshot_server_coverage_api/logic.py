"""Logic for tool-list snapshot coverage reporting."""
from __future__ import annotations

from statistics import median
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpToolListSnapshot


def get_snapshot_coverage(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Return per-server distinct tool counts and server coverage aggregates."""
    registry_rows = db.execute(
        select(McpServerRegistry.server_id).order_by(McpServerRegistry.server_id)
    ).all()
    server_ids = [row[0] for row in registry_rows]

    snapshot_query = select(
        McpToolListSnapshot.server_id,
        func.count(func.distinct(McpToolListSnapshot.tool_name)),
    ).group_by(McpToolListSnapshot.server_id)

    if source is not None:
        snapshot_query = snapshot_query.where(
            McpToolListSnapshot.source == source
        )

    snapshot_rows = db.execute(snapshot_query).all()
    counts_by_server = {
        row[0]: int(row[1])
        for row in snapshot_rows
    }

    per_server: List[Dict[str, object]] = []
    for server_id in server_ids:
        per_server.append(
            {
                "server_id": server_id,
                "tool_count": counts_by_server.get(server_id, 0),
            }
        )

    tool_counts = [int(item["tool_count"]) for item in per_server]
    servers_with_tools = sum(count > 0 for count in tool_counts)
    servers_total = len(server_ids)
    servers_without_tools = servers_total - servers_with_tools

    return {
        "source": source,
        "servers_total": servers_total,
        "servers_with_tools": servers_with_tools,
        "servers_without_tools": servers_without_tools,
        "median_tools_per_server": (
            float(median(tool_counts)) if tool_counts else 0.0
        ),
        "per_server": per_server,
    }


def compute_snapshot_coverage(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Compatibility alias for callers using the computation naming convention."""
    return get_snapshot_coverage(db, source)


def snapshot_coverage(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Compatibility alias for callers using the service naming convention."""
    return get_snapshot_coverage(db, source)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    McpToolListSnapshot.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine)

    db = SessionLocal()
    db.add_all(
        [
            McpServerRegistry(server_id="server-a"),
            McpServerRegistry(server_id="server-b"),
            McpServerRegistry(server_id="server-c"),
        ]
    )
    db.flush()
    db.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="server-a",
                tool_name="search",
                read_date="2026-01-01",
                source="registry",
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-a",
                tool_name="fetch",
                read_date="2026-01-01",
                source="registry",
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-b",
                tool_name="search",
                read_date="2026-01-01",
                source="registry",
            ),
        ]
    )
    db.commit()

    test_app = FastAPI()

    @test_app.get("/api/tools/snapshot-coverage")
    def coverage_endpoint(
        source: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return get_snapshot_coverage(db, source)

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/tools/snapshot-coverage")
    payload = response.json()
    assert response.status_code == 200
    assert payload["servers_total"] == 3
    assert payload["servers_with_tools"] == 2
    assert payload["servers_without_tools"] == 1
    assert payload["per_server"][0]["tool_count"] == 2
    print("PASS")
    db.close()
    engine.dispose()