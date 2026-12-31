"""logic.py -- handshake capability frequency and protocol-version aggregation."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _utc_cutoff(days: int) -> datetime:
    """Return the beginning of the day ``days`` days ago."""
    days = max(1, int(days))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return (now - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)


def _as_naive_utc(value: Any) -> Any:
    if not isinstance(value, datetime):
        return value
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def capabilities_mix(db: Session, days: int) -> Dict[str, Any]:
    """Compute capability-key and protocol-version distributions."""
    cutoff = _utc_cutoff(days)

    statement = select(
        McpHandshakeReading.server_id,
        McpHandshakeReading.capabilities,
        McpHandshakeReading.protocol_version,
        McpHandshakeReading.observed_at,
    )

    # PostgreSQL uses date_trunc for the calendar-day boundary.  The Python
    # fallback keeps the same behavior for the SQLite contract harness.
    try:
        dialect_name = db.get_bind().dialect.name
    except Exception:
        dialect_name = ""

    if dialect_name == "postgresql":
        statement = statement.where(
            func.date_trunc("day", McpHandshakeReading.observed_at) >= cutoff
        )
    else:
        statement = statement.where(McpHandshakeReading.observed_at >= cutoff)

    rows = db.execute(statement).all()

    capability_counts: Counter[str] = Counter()
    capability_servers: Dict[str, set[Any]] = defaultdict(set)
    protocol_counts: Counter[str] = Counter()
    unreadable = 0

    for server_id, capabilities, protocol_version, observed_at in rows:
        observed_at = _as_naive_utc(observed_at)
        if not isinstance(observed_at, datetime) or observed_at < cutoff:
            continue

        version = protocol_version if protocol_version not in (None, "") else "unknown"
        protocol_counts[str(version)] += 1

        if not isinstance(capabilities, dict):
            unreadable += 1
            continue

        for key in capabilities:
            key_name = str(key)
            capability_counts[key_name] += 1
            capability_servers[key_name].add(server_id)

    capability_keys: List[Dict[str, Any]] = [
        {
            "key": key,
            "count": int(capability_counts[key]),
            "servers": int(len(capability_servers[key])),
        }
        for key in sorted(capability_counts)
    ]
    protocol_versions: List[Dict[str, Any]] = [
        {"version": version, "count": int(protocol_counts[version])}
        for version in sorted(protocol_counts)
    ]

    return {
        "capability_keys": capability_keys,
        "protocol_versions": protocol_versions,
        "unreadable_capabilities": int(unreadable),
    }


def get_capability_mix(db: Session, days: int) -> Dict[str, Any]:
    return capabilities_mix(db, days)


def handshake_capabilities_mix(db: Session, days: int) -> Dict[str, Any]:
    return capabilities_mix(db, days)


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
    TestingSession = sessionmaker(bind=engine)

    testing_db = TestingSession()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    testing_db.add_all(
        [
            McpHandshakeReading(
                server_id="server-a",
                capabilities={"tools": {}},
                protocol_version="v1",
                observed_at=now,
                read_date=now.date(),
            ),
            McpHandshakeReading(
                server_id="server-b",
                capabilities={"tools": {}},
                protocol_version="v1",
                observed_at=now,
                read_date=now.date(),
            ),
            McpHandshakeReading(
                server_id="server-c",
                capabilities=None,
                protocol_version="v1",
                observed_at=now,
                read_date=now.date(),
            ),
        ]
    )
    testing_db.commit()

    that_app = FastAPI()

    @that_app.get("/api/handshake/capabilities/mix")
    def mix_endpoint(days: int = 30, db: Session = Depends(get_session)):
        result = capabilities_mix(db, days)
        return {"days": days, **result}

    that_app.dependency_overrides[get_session] = lambda: testing_db
    response = TestClient(that_app).get("/api/handshake/capabilities/mix?days=30")
    payload = response.json()
    assert response.status_code == 200
    assert payload["capability_keys"]
    assert payload["unreadable_capabilities"] == 1
    assert len(payload["protocol_versions"]) == 1
    print("PASS")