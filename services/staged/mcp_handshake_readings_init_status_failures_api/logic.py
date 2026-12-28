"""Data and computation layer for MCP handshake initialization failures."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading


def get_handshake_init_failures(db: Session) -> Dict[str, Any]:
    """Summarize handshake failures and identify the worst-offending servers."""
    init_failure = or_(
        McpHandshakeReading.init_status.is_(None),
        McpHandshakeReading.init_status != 200,
    )
    tools_failure = or_(
        McpHandshakeReading.tools_status.is_(None),
        McpHandshakeReading.tools_status != 200,
    )

    total_reads = int(
        db.execute(
            select(func.count()).select_from(McpHandshakeReading)
        ).scalar_one()
    )
    init_failures = int(
        db.execute(
            select(func.count())
            .select_from(McpHandshakeReading)
            .where(init_failure)
        ).scalar_one()
    )
    tools_failures = int(
        db.execute(
            select(func.count())
            .select_from(McpHandshakeReading)
            .where(tools_failure)
        ).scalar_one()
    )

    init_status_rows = db.execute(
        select(McpHandshakeReading.init_status, func.count())
        .where(McpHandshakeReading.init_status.is_not(None))
        .group_by(McpHandshakeReading.init_status)
        .order_by(McpHandshakeReading.init_status)
    ).all()
    tools_status_rows = db.execute(
        select(McpHandshakeReading.tools_status, func.count())
        .where(McpHandshakeReading.tools_status.is_not(None))
        .group_by(McpHandshakeReading.tools_status)
        .order_by(McpHandshakeReading.tools_status)
    ).all()

    init_max = func.coalesce(func.max(McpHandshakeReading.init_status), 0)
    tools_max = func.coalesce(func.max(McpHandshakeReading.tools_status), 0)
    tool_count_max = func.coalesce(func.max(McpHandshakeReading.tool_count), 0)
    failure_score = (
        func.sum(case((init_failure, 1), else_=0))
        + func.sum(case((tools_failure, 1), else_=0))
    )

    worst_rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            init_max.label("init_status"),
            tools_max.label("tools_status"),
            tool_count_max.label("tool_count"),
        )
        .where(or_(init_failure, tools_failure))
        .group_by(McpHandshakeReading.server_id)
        .order_by(
            failure_score.desc(),
            init_max.desc(),
            tools_max.desc(),
            McpHandshakeReading.server_id,
        )
        .limit(20)
    ).all()

    denominator = total_reads or 1
    return {
        "total_reads": total_reads,
        "init_failure_rate": init_failures / denominator,
        "tools_failure_rate": tools_failures / denominator,
        "by_init_status": [
            {"status": int(status), "count": int(count)}
            for status, count in init_status_rows
        ],
        "by_tools_status": [
            {"status": int(status), "count": int(count)}
            for status, count in tools_status_rows
        ],
        "worst_servers": [
            {
                "server_id": str(server_id),
                "init_status": int(init_status),
                "tools_status": int(tools_status),
                "tool_count": int(tool_count),
            }
            for server_id, init_status, tools_status, tool_count in worst_rows
        ],
    }


get_init_failures = get_handshake_init_failures
compute_init_failures = get_handshake_init_failures
init_status_failures = get_handshake_init_failures


if __name__ == "__main__":
    from datetime import date

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    server_id="healthy",
                    read_date=date.today(),
                    init_status=200,
                    tools_status=200,
                    tool_count=3,
                ),
                McpHandshakeReading(
                    server_id="init-failure-a",
                    read_date=date.today(),
                    init_status=500,
                    tools_status=200,
                    tool_count=0,
                ),
                McpHandshakeReading(
                    server_id="init-failure-b",
                    read_date=date.today(),
                    init_status=500,
                    tools_status=200,
                    tool_count=0,
                ),
                McpHandshakeReading(
                    server_id="tools-failure",
                    read_date=date.today(),
                    init_status=200,
                    tools_status=404,
                    tool_count=2,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshake/init-failures")
    def init_failures_endpoint(db: Session = Depends(get_session)):
        return get_handshake_init_failures(db)

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/init-failures")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_reads"] == 4
        init_counts = {
            row["status"]: row["count"] for row in payload["by_init_status"]
        }
        tools_counts = {
            row["status"]: row["count"] for row in payload["by_tools_status"]
        }
        assert init_counts[200] == 2
        assert init_counts[500] == 2
        assert tools_counts[200] == 3
        assert tools_counts[404] == 1
        assert payload["worst_servers"]
        assert payload["init_failure_rate"] == 0.5
        assert payload["tools_failure_rate"] == 0.25

    print("PASS")