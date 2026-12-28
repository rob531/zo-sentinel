"""logic.py -- source-mix aggregation for MCP tool-list snapshots."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def source_mix(db: Session, limit: Optional[int] = None) -> Dict[str, Any]:
    """Aggregate tool-list snapshots by source using the real app session."""
    total_rows, distinct_servers, distinct_tools = db.execute(
        select(
            func.count(McpToolListSnapshot.id),
            func.count(func.distinct(McpToolListSnapshot.server_id)),
            func.count(func.distinct(McpToolListSnapshot.tool_name)),
        )
    ).one()

    rows = db.execute(
        select(
            McpToolListSnapshot.source,
            func.count(McpToolListSnapshot.id).label("rows"),
            func.count(func.distinct(McpToolListSnapshot.server_id)).label("servers"),
            func.count(func.distinct(McpToolListSnapshot.tool_name)).label("tools"),
        )
        .group_by(McpToolListSnapshot.source)
        .order_by(func.count(McpToolListSnapshot.id).desc(), McpToolListSnapshot.source)
    ).all()

    total = int(total_rows or 0)
    by_source: List[Dict[str, Any]] = []
    for source, row_count, server_count, tool_count in rows:
        count = int(row_count or 0)
        by_source.append(
            {
                "source": source if source is not None else "unknown",
                "rows": count,
                "servers": int(server_count or 0),
                "tools": int(tool_count or 0),
                "pct_of_rows": round((count / total) * 100, 2) if total else 0.0,
            }
        )

    if limit is not None:
        by_source = by_source[: max(0, int(limit))]

    return {
        "total_rows": total,
        "distinct_servers": int(distinct_servers or 0),
        "distinct_tools": int(distinct_tools or 0),
        "by_source": by_source,
    }


# Compatibility aliases for thin routers that use a descriptive helper name.
get_source_mix = source_mix
aggregate_source_mix = source_mix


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
    McpToolListSnapshot.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id=1,
                read_date=datetime(2024, 1, 1),
                tool_name="search",
                source="registry",
            ),
            McpToolListSnapshot(
                id=2,
                server_id=2,
                read_date=datetime(2024, 1, 2),
                tool_name="fetch",
                source="registry",
            ),
            McpToolListSnapshot(
                id=3,
                server_id=3,
                read_date=datetime(2024, 1, 3),
                tool_name="search",
                source="manual",
            ),
            McpToolListSnapshot(
                id=4,
                server_id=1,
                read_date=datetime(2024, 1, 4),
                tool_name="lookup",
                source="manual",
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    test_app = FastAPI()

    @test_app.get("/api/tool-snapshots/source-mix")
    def read_source_mix(session: Session = Depends(get_session)):
        return source_mix(session)

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/tool-snapshots/source-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 4
    assert payload["distinct_servers"] == 3
    assert len(payload["by_source"]) == 2
    assert payload["by_source"][0]["rows"] >= payload["by_source"][1]["rows"]
    print("PASS")
    testing_session.close()
    engine.dispose()