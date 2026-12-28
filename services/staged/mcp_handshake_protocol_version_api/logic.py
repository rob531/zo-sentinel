"""Logic for the MCP handshake protocol-version API."""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from sqlalchemy import case, distinct, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def protocol_version_stats(db: Session) -> List[Dict[str, object]]:
    """Return protocol-version row, server, and failed-init counts."""
    failed_init = case(
        (
            or_(
                McpHandshakeReading.init_status.notin_((200, 0)),
                McpHandshakeReading.init_status.is_(None),
            ),
            1,
        ),
        else_=0,
    )

    rows = db.execute(
        select(
            McpHandshakeReading.protocol_version,
            func.count(McpHandshakeReading.id),
            func.count(distinct(McpHandshakeReading.server_id)),
            func.coalesce(func.sum(failed_init), 0),
        ).group_by(McpHandshakeReading.protocol_version)
    ).all()

    versions = [
        {
            "protocol_version": protocol_version or "unknown",
            "rows": int(row_count),
            "servers": int(server_count),
            "failed_init_rows": int(failed_count or 0),
        }
        for protocol_version, row_count, server_count, failed_count in rows
    ]
    versions.sort(
        key=lambda item: (
            item["protocol_version"] == "unknown",
            str(item["protocol_version"]),
        )
    )
    return versions


def protocol_version_totals(db: Session) -> Dict[str, int]:
    """Return total handshake rows and distinct servers."""
    row = db.execute(
        select(
            func.count(McpHandshakeReading.id),
            func.count(distinct(McpHandshakeReading.server_id)),
        )
    ).one()
    return {"total_rows": int(row[0] or 0), "total_servers": int(row[1] or 0)}


# Compatibility names for the service's data-layer consumers.
get_protocol_version_stats = protocol_version_stats
protocol_version_summary = protocol_version_stats
get_protocol_version_summary = protocol_version_stats
protocol_versions = protocol_version_stats
get_protocol_versions = protocol_version_stats
handshake_protocol_versions = protocol_version_stats
get_handshake_protocol_versions = protocol_version_stats
protocol_version_breakdown = protocol_version_stats
get_protocol_version_breakdown = protocol_version_stats
get_handshake_protocol_version_breakdown = protocol_version_stats
get_protocol_version_totals = protocol_version_totals
protocol_version_counts = protocol_version_stats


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
    TestSession = sessionmaker(bind=test_engine, autoflush=False)

    with TestSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-a",
                    read_date=datetime(2025, 1, 1),
                    init_status=200,
                    protocol_version="2024-11-05",
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-b",
                    read_date=datetime(2025, 1, 1),
                    init_status=200,
                    protocol_version="2024-11-05",
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-c",
                    read_date=datetime(2025, 1, 1),
                    init_status=500,
                    protocol_version="2025-03-26",
                ),
                McpHandshakeReading(
                    id=4,
                    server_id="server-d",
                    read_date=datetime(2025, 1, 1),
                    init_status=200,
                    protocol_version=None,
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()

    @local_app.get("/api/handshake/protocol-version")
    def local_protocol_version_endpoint(db: Session = Depends(get_session)):
        versions = protocol_version_stats(db)
        totals = protocol_version_totals(db)
        return {
            "total_rows": totals["total_rows"],
            "total_servers": totals["total_servers"],
            "versions": versions,
        }

    def override_get_session():
        with TestSession() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(local_app).get("/api/handshake/protocol-version")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["versions"]) == 3
    assert next(
        item
        for item in payload["versions"]
        if item["protocol_version"] == "2025-03-26"
    )["failed_init_rows"] == 1
    assert next(
        item for item in payload["versions"] if item["protocol_version"] == "unknown"
    )["rows"] == 1
    assert sum(item["rows"] for item in payload["versions"]) == payload["total_rows"]
    print("PASS")