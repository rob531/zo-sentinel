"""Data and computation layer for the handshake status mix service."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _date_value(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def handshake_status_mix(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return the status mix for handshake readings from the last ``days`` days."""
    cutoff = date.today() - timedelta(days=max(0, int(days)))
    rows = db.execute(
        select(
            McpHandshakeReading.read_date,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            McpHandshakeReading.protocol_version,
            McpHandshakeReading.server_id,
            McpHandshakeReading.tool_count,
        ).where(McpHandshakeReading.read_date >= cutoff)
    ).all()

    init_status: Dict[str, int] = {}
    tools_status: Dict[str, int] = {}
    protocol_counts: Dict[str, int] = {}
    read_date_counts: Dict[str, int] = {}
    servers = set()
    tool_count_total = 0
    tool_count_rows = 0

    for (
        read_date,
        init_code,
        tools_code,
        protocol_version,
        server_id,
        tool_count,
    ) in rows:
        init_key = str(init_code) if init_code is not None else "unknown"
        tools_key = str(tools_code) if tools_code is not None else "unknown"
        init_status[init_key] = init_status.get(init_key, 0) + 1
        tools_status[tools_key] = tools_status.get(tools_key, 0) + 1

        protocol_key = (
            str(protocol_version) if protocol_version is not None else "unknown"
        )
        protocol_counts[protocol_key] = protocol_counts.get(protocol_key, 0) + 1

        date_key = _date_value(read_date)
        read_date_counts[date_key] = read_date_counts.get(date_key, 0) + 1

        if server_id is not None:
            servers.add(server_id)
        if tool_count is not None:
            tool_count_total += int(tool_count)
            tool_count_rows += 1

    protocol_versions = [
        {"protocol_version": version, "count": count}
        for version, count in sorted(
            protocol_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    read_dates = [
        {"read_date": read_date_value, "count": count}
        for read_date_value, count in sorted(read_date_counts.items())
    ]

    return {
        "total_readings": len(rows),
        "init_status": dict(sorted(init_status.items())),
        "tools_status": dict(sorted(tools_status.items())),
        "protocol_versions": protocol_versions,
        "avg_tool_count": (
            float(tool_count_total) / tool_count_rows if tool_count_rows else 0.0
        ),
        "servers_seen": len(servers),
        "read_dates": read_dates,
    }


def get_status_mix(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the conventional service name."""
    return handshake_status_mix(db, days)


def status_mix(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the conventional service name."""
    return handshake_status_mix(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine)

    def testing_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    seed_session = TestingSession()
    seed_session.add_all(
        [
            McpHandshakeReading(
                read_date=date.today(),
                server_id="server-a",
                init_status=200,
                tools_status=200,
                protocol_version="2024-11-05",
                tool_count=4,
            ),
            McpHandshakeReading(
                read_date=date.today(),
                server_id="server-b",
                init_status=200,
                tools_status=200,
                protocol_version="2025-03-26",
                tool_count=6,
            ),
            McpHandshakeReading(
                read_date=date.today(),
                server_id="server-c",
                init_status=500,
                tools_status=500,
                protocol_version="2025-03-26",
                tool_count=2,
            ),
        ]
    )
    seed_session.commit()
    seed_session.close()

    test_app = FastAPI()

    @test_app.get("/api/handshake/status-mix")
    def status_mix_route(days: int = 30, session: Session = Depends(get_session)):
        return handshake_status_mix(session, days)

    test_app.dependency_overrides[get_session] = testing_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/status-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_readings"] == 3
        assert payload["init_status"]["200"] == 2
        assert payload["init_status"]["500"] == 1
        assert len(payload["protocol_versions"]) == 2

    print("PASS")