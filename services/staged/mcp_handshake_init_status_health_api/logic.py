"""Data and computation layer for MCP handshake health reporting."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpServerRegistry


def get_handshake_health(db: Session, days: int) -> Dict[str, object]:
    """Return handshake status buckets using each server's latest reading."""
    cutoff = date.today() - timedelta(days=days)
    rows = db.execute(
        select(
            McpHandshakeReading,
            McpServerRegistry.name,
            McpServerRegistry.url,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpHandshakeReading.server_id,
        )
        .where(McpHandshakeReading.read_date >= cutoff)
        .order_by(
            McpHandshakeReading.server_id,
            McpHandshakeReading.read_date.desc(),
            McpHandshakeReading.observed_at.desc(),
            McpHandshakeReading.id.desc(),
        )
    ).all()

    latest = {}
    for reading, _server_name, _server_url in rows:
        latest.setdefault(reading.server_id, reading)

    readings = list(latest.values())
    total_servers = len(readings)
    init_ok = sum(1 for reading in readings if reading.init_status != 0)
    init_failed = total_servers - init_ok
    tools_ok = sum(1 for reading in readings if reading.tools_status != 0)
    tools_failed = total_servers - tools_ok
    protocols = Counter(reading.protocol_version for reading in readings)

    by_protocol: List[Dict[str, object]] = [
        {"protocol_version": protocol_version, "count": int(count)}
        for protocol_version, count in sorted(
            protocols.items(), key=lambda item: (item[0] is None, item[0] or "")
        )
    ]

    return {
        "days": int(days),
        "total_servers": total_servers,
        "init_ok": init_ok,
        "init_failed": init_failed,
        "init_failure_rate": (init_failed / total_servers) if total_servers else 0.0,
        "tools_ok": tools_ok,
        "tools_failed": tools_failed,
        "by_protocol": by_protocol,
    }


handshake_health = get_handshake_health
handshake_init_status_health = get_handshake_health
get_handshake_init_status_health = get_handshake_health


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    McpServerRegistry.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db:
        db.add_all(
            [
                McpServerRegistry(server_id="server-1", name="Server One"),
                McpServerRegistry(server_id="server-2", name="Server Two"),
                McpServerRegistry(server_id="server-3", name="Server Three"),
            ]
        )
        db.commit()

        observed_at = datetime.now(timezone.utc)
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-1",
                    read_date=date.today(),
                    observed_at=observed_at,
                    init_status=0,
                    tools_status=200,
                    protocol_version="2025-06-18",
                    server_version="1.0.0",
                    server_name="Server One",
                    tool_count=3,
                    capabilities="tools",
                    source="self-test",
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-2",
                    read_date=date.today(),
                    observed_at=observed_at,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2025-06-18",
                    server_version="1.0.0",
                    server_name="Server Two",
                    tool_count=4,
                    capabilities="tools",
                    source="self-test",
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-3",
                    read_date=date.today(),
                    observed_at=observed_at,
                    init_status=200,
                    tools_status=0,
                    protocol_version="2025-06-18",
                    server_version="1.0.0",
                    server_name="Server Three",
                    tool_count=2,
                    capabilities="tools",
                    source="self-test",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_session():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = override_session

    @that_app.get("/self-test")
    def self_test(days: int = 30, db: Session = Depends(get_session)):
        return get_handshake_health(db, days)

    response = TestClient(that_app).get("/self-test", params={"days": 30})
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_servers"] == 3
    assert payload["init_failed"] == 1
    assert payload["init_ok"] == 2
    assert payload["by_protocol"] == [
        {"protocol_version": "2025-06-18", "count": 3}
    ]
    print("PASS")