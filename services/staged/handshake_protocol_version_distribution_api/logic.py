"""logic.py -- protocol version distribution over the real handshake readings."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def get_protocol_version_distribution(db: Session) -> Dict[str, Any]:
    """Return protocol-version counts, shares, and latest observation times."""
    rows = db.execute(
        select(
            McpHandshakeReading.protocol_version,
            func.count(McpHandshakeReading.id),
            func.max(McpHandshakeReading.observed_at),
        )
        .group_by(McpHandshakeReading.protocol_version)
    ).all()

    total_rows = sum(int(count) for _, count, _ in rows)
    null_count = 0
    versions: List[Dict[str, Any]] = []

    for protocol_version, count, latest_observed_at in rows:
        count = int(count)
        if protocol_version is None or not str(protocol_version).strip():
            null_count += count
            continue
        versions.append(
            {
                "protocol_version": protocol_version,
                "count": count,
                "share": count / total_rows if total_rows else 0.0,
                "latest_observed_at": latest_observed_at,
            }
        )

    versions.sort(key=lambda item: (-item["count"], item["protocol_version"]))
    return {
        "total_rows": total_rows,
        "null_count": null_count,
        "versions": versions,
    }


def protocol_version_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the distribution computation."""
    return get_protocol_version_distribution(db)


if __name__ == "__main__":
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
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-1",
                    read_date=datetime(2025, 1, 1),
                    protocol_version="2025-06-18",
                    server_version="1.0.0",
                    tool_count=3,
                    init_status="ok",
                    tools_status="ok",
                    observed_at=datetime(2025, 1, 1),
                ),
                McpHandshakeReading(
                    server_id="server-2",
                    read_date=datetime(2025, 1, 1),
                    protocol_version="2025-06-18",
                    server_version="1.0.0",
                    tool_count=3,
                    init_status="ok",
                    tools_status="ok",
                    observed_at=datetime(2025, 1, 2),
                ),
                McpHandshakeReading(
                    server_id="server-3",
                    read_date=datetime(2025, 1, 1),
                    protocol_version="2024-11-05",
                    server_version="0.9.0",
                    tool_count=2,
                    init_status="ok",
                    tools_status="ok",
                    observed_at=datetime(2025, 1, 3),
                ),
                McpHandshakeReading(
                    server_id="server-4",
                    read_date=datetime(2025, 1, 1),
                    protocol_version=None,
                    server_version="0.8.0",
                    tool_count=1,
                    init_status="ok",
                    tools_status="ok",
                    observed_at=datetime(2025, 1, 4),
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/handshake/protocol-versions")
    def protocol_versions(db: Session = Depends(get_session)):
        return get_protocol_version_distribution(db)

    def override_get_session():
        with TestingSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/handshake/protocol-versions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 4
    assert payload["null_count"] == 1
    assert payload["versions"][0]["protocol_version"] == "2025-06-18"
    assert payload["versions"][0]["count"] == 2
    print("PASS")