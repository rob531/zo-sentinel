from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Dict

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading


def get_capability_keys_coverage(db: Session) -> Dict[str, Any]:
    """Compute capability-key readings and distinct-server coverage."""
    rows = db.execute(
        select(
            McpHandshakeReading.capabilities,
            McpHandshakeReading.server_id,
        )
    ).all()

    total_readings = len(rows)
    distinct_servers: set[str] = set()
    reading_counts: Dict[str, int] = {}
    server_sets: Dict[str, set[str]] = {}

    for capabilities, server_id in rows:
        if server_id is not None:
            distinct_servers.add(str(server_id))

        if isinstance(capabilities, (str, bytes, bytearray)):
            try:
                capabilities = json.loads(capabilities)
            except (TypeError, ValueError, json.JSONDecodeError):
                continue

        if not isinstance(capabilities, dict):
            continue

        for key in capabilities:
            key_name = str(key)
            reading_counts[key_name] = reading_counts.get(key_name, 0) + 1
            server_sets.setdefault(key_name, set())
            if server_id is not None:
                server_sets[key_name].add(str(server_id))

    keys = [
        {
            "key": key,
            "readings": readings,
            "servers": len(server_sets.get(key, set())),
        }
        for key, readings in reading_counts.items()
    ]
    keys.sort(key=lambda item: (-item["readings"], item["key"]))

    return {
        "total_readings": total_readings,
        "distinct_servers": len(distinct_servers),
        "keys": keys,
    }


capability_keys_coverage = get_capability_keys_coverage
compute_capability_keys_coverage = get_capability_keys_coverage
get_capability_coverage = get_capability_keys_coverage


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-a",
                    read_date=date(2025, 1, 1),
                    observed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                    capabilities={"auth": True, "tools": True},
                ),
                McpHandshakeReading(
                    server_id="server-b",
                    read_date=date(2025, 1, 2),
                    observed_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                    capabilities={"auth": True, "streaming": True},
                ),
                McpHandshakeReading(
                    server_id="server-a",
                    read_date=date(2025, 1, 3),
                    observed_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                    capabilities={"tools": True, "streaming": True},
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshake/capability-keys")
    def capability_keys_endpoint(db: Session = Depends(get_session)):
        return get_capability_keys_coverage(db)

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/capability-keys")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_readings"] == 3
        assert payload["distinct_servers"] == 2
        auth = next(item for item in payload["keys"] if item["key"] == "auth")
        assert auth["readings"] == 2
        assert auth["servers"] == 2

    print("PASS")