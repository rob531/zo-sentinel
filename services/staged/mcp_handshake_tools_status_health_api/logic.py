"""logic.py -- the service's data/computation layer (one concern, one file).

Reads MCP handshake observations from the real application database and
summarizes the health of the tools phase.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def tools_status_health(db: Session) -> Dict[str, Any]:
    """Summarize tools-status readings and protocol-version frequencies."""
    rows = db.execute(
        select(
            McpHandshakeReading.tools_status,
            McpHandshakeReading.protocol_version,
        )
    ).all()

    by_status: Dict[str, int] = {"0": 0, "1": 0, "2": 0, "other": 0}
    protocol_counts: Dict[Any, int] = {}

    for tools_status, protocol_version in rows:
        if tools_status in (0, 1, 2):
            status_key = str(tools_status)
        else:
            status_key = "other"
        by_status[status_key] += 1
        protocol_counts[protocol_version] = protocol_counts.get(protocol_version, 0) + 1

    total_readings = len(rows)
    success_count = by_status["1"]
    success_rate = success_count / total_readings if total_readings else 0.0

    protocol_versions = [
        {"version": version, "count": count}
        for version, count in sorted(
            protocol_counts.items(),
            key=lambda item: (item[0] is not None, str(item[0])),
        )
    ]

    return {
        "by_status": by_status,
        "success_rate": success_rate,
        "total_readings": total_readings,
        "protocol_versions": protocol_versions,
    }


if __name__ == "__main__":
    from datetime import date, datetime, timezone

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
    McpHandshakeReading.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    session = TestingSession()
    statuses = [1, 1, 0, 0, 7]
    for index, status in enumerate(statuses, start=1):
        session.add(
            McpHandshakeReading(
                id=index,
                read_date=date.today(),
                server_id=f"server-{index}",
                observed_at=datetime.now(timezone.utc),
                protocol_version="2025-03-26" if index <= 3 else "2025-06-18",
                tools_status=status,
                init_status=1,
                tool_count=3,
            )
        )
    session.commit()

    def override_get_session():
        testing_session = TestingSession()
        try:
            yield testing_session
        finally:
            testing_session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshake/tools-status-health")
    def tools_status_health_route(db: Session = Depends(get_session)):
        return tools_status_health(db)

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/tools-status-health")
        assert response.status_code == 200
        payload = response.json()
        assert payload["by_status"]["1"] == 2
        assert payload["by_status"]["other"] == 1
        assert payload["total_readings"] == 5
        assert payload["success_rate"] == 0.4

    session.close()
    engine.dispose()
    print("PASS")