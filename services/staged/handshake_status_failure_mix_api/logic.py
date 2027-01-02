"""logic.py -- the service's data/computation layer.

Reads handshake readings from the real application database and derives
status-pair, success, and degradation metrics.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _as_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def handshake_status_failure_mix(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return the handshake status-pair mix for the requested day window."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 30
    days = max(1, min(365, days))
    cutoff = date.today() - timedelta(days=days)

    rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.read_date,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            McpHandshakeReading.protocol_version,
            McpHandshakeReading.tool_count,
            McpHandshakeReading.observed_at,
        )
    ).all()

    counts: Dict[str, int] = {}
    servers: Dict[str, Set[Any]] = {}
    total = 0
    success_count = 0
    degraded_count = 0

    for row in rows:
        reading_date = _as_date(row.read_date)
        if reading_date is not None and reading_date < cutoff:
            continue

        total += 1
        pair = f"init:{row.init_status}/tools:{row.tools_status}"
        counts[pair] = counts.get(pair, 0) + 1
        servers.setdefault(pair, set()).add(row.server_id)

        if row.init_status == 200 and row.tools_status == 200:
            success_count += 1
        else:
            degraded_count += 1

    status_pairs: List[Dict[str, Any]] = [
        {
            "pair": pair,
            "count": count,
            "servers": len(servers.get(pair, set())),
        }
        for pair, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ][:40]

    success_rate = float(success_count / total) if total else 0.0

    return {
        "days": days,
        "status_pairs": status_pairs,
        "success_rate": success_rate,
        "degraded_count": degraded_count,
        "total": total,
    }


def status_failure_mix(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the service's public computation name."""
    return handshake_status_failure_mix(db, days)


if __name__ == "__main__":
    from fastapi import FastAPI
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
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    today = date.today()
    with testing_session() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    server_id="server-a",
                    read_date=today,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    tool_count=4,
                ),
                McpHandshakeReading(
                    server_id="server-b",
                    read_date=today,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    tool_count=6,
                ),
                McpHandshakeReading(
                    server_id="server-c",
                    read_date=today,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    tool_count=5,
                ),
                McpHandshakeReading(
                    server_id="server-d",
                    read_date=today,
                    init_status=200,
                    tools_status=500,
                    protocol_version="2024-11-05",
                    tool_count=0,
                ),
                McpHandshakeReading(
                    server_id="server-e",
                    read_date=today,
                    init_status=404,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    tool_count=0,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with testing_session() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/status-failure-mix")
    def status_failure_mix_endpoint(days: int = 30):
        with testing_session() as session:
            return handshake_status_failure_mix(session, days)

    response = TestClient(test_app).get("/api/handshake/status-failure-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 5
    assert sum(item["count"] for item in payload["status_pairs"]) == 5
    assert payload["success_rate"] == 0.6
    assert payload["degraded_count"] == 2
    print("PASS")