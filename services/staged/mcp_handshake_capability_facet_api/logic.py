"""Logic for the MCP handshake capability facet service."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _clamp_days(days: Any) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 30
    return max(1, min(365, value))


def _capability_keys(value: Any) -> List[str]:
    """Return advertised top-level capability keys without trusting JSON shape."""
    if value is None:
        return []

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []

    if not isinstance(value, dict):
        return []

    return [str(key) for key in value.keys()]


def _failure(value: Any) -> bool:
    return value is not None and value == 0


def _timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.isoformat()
        return value.isoformat()
    return str(value)


def summarize_capability_facets(db: Session, days: Any = 30) -> Dict[str, Any]:
    """Summarize handshake capabilities observed during the requested period."""
    days = _clamp_days(days)
    cutoff = date.today() - timedelta(days=days)

    readings = list(
        db.execute(
            select(McpHandshakeReading)
            .where(McpHandshakeReading.read_date >= cutoff)
            .order_by(
                McpHandshakeReading.observed_at.desc(),
                McpHandshakeReading.id.desc(),
            )
        ).scalars()
    )

    capability_counts: Dict[str, int] = {}
    protocol_counts: Dict[str, int] = {}
    server_ids = set()
    init_failures = 0
    tools_failures = 0
    recent: List[Dict[str, Any]] = []

    for reading in readings:
        if reading.server_id is not None:
            server_ids.add(reading.server_id)

        protocol = reading.protocol_version
        protocol_key = "unknown" if protocol is None else str(protocol)
        protocol_counts[protocol_key] = protocol_counts.get(protocol_key, 0) + 1

        if _failure(reading.init_status):
            init_failures += 1
        if _failure(reading.tools_status):
            tools_failures += 1

        keys = _capability_keys(reading.capabilities)
        for key in set(keys):
            capability_counts[key] = capability_counts.get(key, 0) + 1

        recent.append(
            {
                "server_id": reading.server_id,
                "server_name": reading.server_name,
                "protocol_version": protocol_key,
                "capability_keys": keys,
                "tool_count": reading.tool_count,
                "observed_at": _timestamp(reading.observed_at),
            }
        )

    by_capability_key = [
        {"key": key, "count": count}
        for key, count in sorted(
            capability_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    by_protocol_version = [
        {"protocol_version": version, "count": count}
        for version, count in sorted(
            protocol_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    return {
        "days": days,
        "total_readings": len(readings),
        "servers": len(server_ids),
        "by_capability_key": by_capability_key,
        "by_protocol_version": by_protocol_version,
        "init_failures": init_failures,
        "tools_failures": tools_failures,
        "recent": recent[:25],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_capability_facets(db: Session, days: Any = 30) -> Dict[str, Any]:
    return summarize_capability_facets(db, days)


def capability_facets_summary(db: Session, days: Any = 30) -> Dict[str, Any]:
    return summarize_capability_facets(db, days)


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
    McpHandshakeReading.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    session = SessionLocal()

    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id="server-a",
                read_date=now.date(),
                init_status=0,
                tools_status=1,
                protocol_version="2024-11-05",
                server_name="Alpha",
                server_version="1.0.0",
                capabilities={"tools": {"list": True}},
                tool_count=3,
                observed_at=now,
            ),
            McpHandshakeReading(
                id=2,
                server_id="server-b",
                read_date=now.date(),
                init_status=1,
                tools_status=1,
                protocol_version="2024-11-05",
                server_name="Beta",
                server_version="1.1.0",
                capabilities={"tools": {"list": True}},
                tool_count=5,
                observed_at=now - timedelta(minutes=1),
            ),
            McpHandshakeReading(
                id=3,
                server_id="server-c",
                read_date=now.date(),
                init_status=1,
                tools_status=1,
                protocol_version="2025-03-26",
                server_name="Gamma",
                server_version="2.0.0",
                capabilities=None,
                tool_count=0,
                observed_at=now - timedelta(minutes=2),
            ),
        ]
    )
    session.commit()

    local_app = FastAPI()

    @local_app.get("/api/handshakes/capability-facets")
    def capability_facets_endpoint(days: int = 30, db: Session = __import__("fastapi").Depends(get_session)):
        return summarize_capability_facets(db, days)

    def override_get_session():
        yield session

    local_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(local_app).get(
        "/api/handshakes/capability-facets", params={"days": 30}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_readings"] == 3
    assert any(item["key"] == "tools" for item in payload["by_capability_key"])
    assert payload["init_failures"] == 1
    assert len(payload["recent"]) <= 25
    print("PASS")
    session.close()
    engine.dispose()