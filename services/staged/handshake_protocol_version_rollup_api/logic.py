"""Logic for the handshake protocol-version adoption rollup."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def protocol_version_rollup(
    db: Session, days: Optional[int] = None
) -> Dict[str, Any]:
    """Return handshake protocol adoption statistics."""
    query = select(
        McpHandshakeReading.server_id,
        McpHandshakeReading.protocol_version,
        McpHandshakeReading.init_status,
        McpHandshakeReading.tools_status,
        McpHandshakeReading.tool_count,
        McpHandshakeReading.server_version,
    )

    if days is not None:
        cutoff = datetime.utcnow() - timedelta(days=days)
        query = query.where(McpHandshakeReading.read_date >= cutoff)

    rows = db.execute(query).all()

    total_readings = len(rows)
    all_servers = set()
    servers_without_protocol_version = set()
    protocol_readings: Dict[str, int] = {}
    protocol_servers: Dict[str, set] = {}
    init_status_counts: Dict[str, int] = {}
    tools_status_counts: Dict[str, int] = {}
    server_versions: Dict[str, int] = {}
    tool_counts = []

    for row in rows:
        server_id = row.server_id
        version = row.protocol_version
        all_servers.add(server_id)

        if version is None:
            servers_without_protocol_version.add(server_id)
        else:
            protocol_readings[version] = protocol_readings.get(version, 0) + 1
            protocol_servers.setdefault(version, set()).add(server_id)

        init_status = row.init_status or "unknown"
        init_status_counts[init_status] = init_status_counts.get(init_status, 0) + 1

        tools_status = row.tools_status or "unknown"
        tools_status_counts[tools_status] = (
            tools_status_counts.get(tools_status, 0) + 1
        )

        server_version = row.server_version or "unknown"
        server_versions[server_version] = server_versions.get(server_version, 0) + 1

        if row.tool_count is not None:
            tool_counts.append(row.tool_count)

    protocol_total = sum(protocol_readings.values())
    protocol_versions = []
    for version in sorted(protocol_readings):
        readings = protocol_readings[version]
        pct = (readings / protocol_total * 100.0) if protocol_total else 0.0
        protocol_versions.append(
            {
                "protocol_version": version,
                "readings": readings,
                "servers": len(protocol_servers[version]),
                "pct": round(pct, 2),
            }
        )

    if tool_counts:
        ordered = sorted(tool_counts)
        midpoint = len(ordered) // 2
        if len(ordered) % 2:
            median_tool_count = ordered[midpoint]
        else:
            median_tool_count = (ordered[midpoint - 1] + ordered[midpoint]) / 2.0
    else:
        median_tool_count = 0

    return {
        "total_readings": total_readings,
        "distinct_servers": len(all_servers),
        "protocol_versions": protocol_versions,
        "init_status_counts": dict(sorted(init_status_counts.items())),
        "tools_status_counts": dict(sorted(tools_status_counts.items())),
        "median_tool_count": median_tool_count,
        "servers_without_protocol_version": len(servers_without_protocol_version),
        "server_versions": [
            {"server_version": version, "readings": server_versions[version]}
            for version in sorted(server_versions)
        ],
    }


get_protocol_version_rollup = protocol_version_rollup
get_rollup = protocol_version_rollup
build_rollup = protocol_version_rollup
compute_rollup = protocol_version_rollup


if __name__ == "__main__":
    from datetime import datetime

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    McpHandshakeReading.__table__.create(engine)

    seed_rows = [
        (1, "server-1", "2024-11-05", "ok", "ok", 2, "1.0.0"),
        (2, "server-2", "2024-11-05", "ok", "degraded", 4, "1.0.1"),
        (3, "server-3", "2025-03-26", "failed", "ok", 6, "2.0.0"),
        (4, "server-4", "2025-03-26", "ok", "ok", 8, "2.0.1"),
        (5, "server-5", None, "ok", "ok", 10, "2.0.2"),
    ]
    with session_factory() as db:
        for row_id, server_id, version, init_status, tools_status, tool_count, server_version in seed_rows:
            db.add(
                McpHandshakeReading(
                    id=row_id,
                    server_id=server_id,
                    read_date=datetime.utcnow(),
                    observed_at=datetime.utcnow(),
                    init_status=init_status,
                    tools_status=tools_status,
                    protocol_version=version,
                    server_version=server_version,
                    capabilities={},
                    tool_count=tool_count,
                    source="self-test",
                )
            )
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/handshake/protocol-versions")
    def handshake_protocol_versions(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return protocol_version_rollup(db)

    def override_get_session():
        with session_factory() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/handshake/protocol-versions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_readings"] == 5
    assert len(payload["protocol_versions"]) == 2
    assert payload["servers_without_protocol_version"] == 1
    assert abs(sum(item["pct"] for item in payload["protocol_versions"]) - 100.0) <= 1.0
    print("PASS")