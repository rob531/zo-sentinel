"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def protocol_version_mix(db: Session) -> Dict[str, Any]:
    """Aggregate handshake readings by protocol version."""
    rows = db.execute(
        select(
            McpHandshakeReading.protocol_version,
            func.count(),
            func.count(func.distinct(McpHandshakeReading.server_id)),
            func.sum(
                case(
                    (
                        McpHandshakeReading.init_status.in_(("ok", "success")),
                        1,
                    ),
                    else_=0,
                )
            ),
            func.avg(McpHandshakeReading.tool_count),
            func.sum(
                case(
                    (
                        McpHandshakeReading.www_auth.isnot(None)
                        & (McpHandshakeReading.www_auth != ""),
                        1,
                    ),
                    else_=0,
                )
            ),
        ).group_by(McpHandshakeReading.protocol_version)
    ).all()

    protocol_versions = [
        {
            "protocol_version": protocol_version or "unknown",
            "readings": int(readings),
            "servers": int(servers),
            "init_ok": int(init_ok or 0),
            "avg_tool_count": float(avg_tool_count or 0.0),
            "with_www_auth": int(with_www_auth or 0),
        }
        for (
            protocol_version,
            readings,
            servers,
            init_ok,
            avg_tool_count,
            with_www_auth,
        ) in rows
    ]

    totals = db.execute(
        select(
            func.count(),
            func.count(func.distinct(McpHandshakeReading.server_id)),
        )
    ).one()

    return {
        "protocol_versions": protocol_versions,
        "totals": {
            "readings": int(totals[0]),
            "servers": int(totals[1]),
        },
    }


get_protocol_version_mix = protocol_version_mix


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
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    with test_session_factory() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-1",
                    read_date=datetime(2025, 1, 1),
                    protocol_version="2024-11-05",
                    init_status="ok",
                    tool_count=2,
                    www_auth="",
                ),
                McpHandshakeReading(
                    server_id="server-2",
                    read_date=datetime(2025, 1, 2),
                    protocol_version="2024-11-05",
                    init_status="ok",
                    tool_count=4,
                    www_auth="Basic realm=test",
                ),
                McpHandshakeReading(
                    server_id="server-1",
                    read_date=datetime(2025, 1, 3),
                    protocol_version="2025-03-26",
                    init_status="error",
                    tool_count=6,
                    www_auth="",
                ),
                McpHandshakeReading(
                    server_id="server-3",
                    read_date=datetime(2025, 1, 4),
                    protocol_version="2024-11-05",
                    init_status="error",
                    tool_count=8,
                    www_auth="Bearer",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with test_session_factory() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshakes/protocol-version-mix")
    def read_protocol_version_mix(db: Session = Depends(get_session)):
        return protocol_version_mix(db)

    response = TestClient(that_app).get("/api/handshakes/protocol-version-mix")
    assert response.status_code == 200
    payload = response.json()
    by_version = {
        item["protocol_version"]: item
        for item in payload["protocol_versions"]
    }
    assert by_version["2024-11-05"]["readings"] == 3
    assert by_version["2025-03-26"]["readings"] == 1
    assert payload["totals"]["readings"] == 4
    assert payload["totals"]["servers"] == 3
    print("PASS")