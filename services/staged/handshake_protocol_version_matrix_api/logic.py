"""logic.py -- protocol version distribution for MCP handshake readings."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def protocol_version_distribution(db: Session) -> Dict[str, Any]:
    """Return protocol-version counts, server counts, and handshake metrics."""
    failed_init = case(
        (McpHandshakeReading.init_status != 0, 1.0),
        (McpHandshakeReading.init_status.is_(None), None),
        else_=0.0,
    )

    rows = db.execute(
        select(
            McpHandshakeReading.protocol_version.label("protocol_version"),
            func.count(McpHandshakeReading.id).label("readings"),
            func.count(distinct(McpHandshakeReading.server_id)).label("servers"),
            func.avg(McpHandshakeReading.tool_count).label("avg_tool_count"),
            func.avg(failed_init).label("failed_init_ratio"),
        )
        .group_by(McpHandshakeReading.protocol_version)
        .order_by(
            func.count(McpHandshakeReading.id).desc(),
            McpHandshakeReading.protocol_version,
        )
    ).all()

    versions = []
    total_readings = 0
    for protocol_version, readings, servers, avg_tool_count, failed_init_ratio in rows:
        reading_count = int(readings or 0)
        total_readings += reading_count
        versions.append(
            {
                "protocol_version": protocol_version or "unknown",
                "readings": reading_count,
                "servers": int(servers or 0),
                "avg_tool_count": float(avg_tool_count or 0.0),
                "failed_init_ratio": float(failed_init_ratio or 0.0),
            }
        )

    return {"total_readings": total_readings, "versions": versions}


def get_protocol_version_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers using the service's read-style name."""
    return protocol_version_distribution(db)


def compute_protocol_version_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers using the computation-style name."""
    return protocol_version_distribution(db)


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)

    session_factory = __import__("sqlalchemy.orm", fromlist=["sessionmaker"]).sessionmaker(
        bind=engine
    )
    db = session_factory()

    rows = [
        McpHandshakeReading(
            id=1,
            server_id="server-a",
            read_date=datetime(2025, 1, 1),
            protocol_version="1.0",
            tool_count=10,
            init_status=0,
        ),
        McpHandshakeReading(
            id=2,
            server_id="server-b",
            read_date=datetime(2025, 1, 1),
            protocol_version="1.0",
            tool_count=20,
            init_status=1,
        ),
        McpHandshakeReading(
            id=3,
            server_id="server-a",
            read_date=datetime(2025, 1, 2),
            protocol_version="1.0",
            tool_count=30,
            init_status=0,
        ),
        McpHandshakeReading(
            id=4,
            server_id="server-c",
            read_date=datetime(2025, 1, 1),
            protocol_version="2.0",
            tool_count=40,
            init_status=0,
        ),
        McpHandshakeReading(
            id=5,
            server_id="server-d",
            read_date=datetime(2025, 1, 1),
            protocol_version="2.0",
            tool_count=50,
            init_status=0,
        ),
        McpHandshakeReading(
            id=6,
            server_id="server-e",
            read_date=datetime(2025, 1, 1),
            protocol_version="3.0",
            tool_count=60,
            init_status=0,
        ),
    ]
    db.add_all(rows)
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()

    @that_app.get("/api/handshake/protocol-versions")
    def handshake_protocol_versions(session: Session = Depends(get_session)):
        return protocol_version_distribution(session)

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/handshake/protocol-versions")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_readings"] == 6
    assert len(payload["versions"]) == 3
    assert payload["versions"][0]["protocol_version"] == "1.0"
    assert payload["versions"][0]["readings"] == 3
    print("PASS")
    db.close()