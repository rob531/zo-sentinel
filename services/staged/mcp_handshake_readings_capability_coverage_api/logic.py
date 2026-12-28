"""Logic for MCP handshake capability coverage over the real application database."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from starlette.testclient import TestClient

from app.db import get_session
from app.models import McpHandshakeReading


def capability_coverage(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return capability counts observed in handshake readings from the last N days."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(
            McpHandshakeReading.capabilities,
            McpHandshakeReading.server_id,
        ).where(McpHandshakeReading.observed_at >= cutoff)
    ).all()

    total_readings = len(rows)
    servers = {server_id for _, server_id in rows if server_id is not None}
    counts: Dict[str, int] = {}

    for capabilities, _ in rows:
        if isinstance(capabilities, str):
            try:
                capabilities = json.loads(capabilities)
            except (TypeError, ValueError):
                continue

        if not isinstance(capabilities, dict):
            continue

        for capability in capabilities:
            key = str(capability)
            counts[key] = counts.get(key, 0) + 1

    capabilities_out: List[Dict[str, Any]] = [
        {
            "capability": capability,
            "count": count,
            "share_pct": (count / total_readings * 100.0) if total_readings else 0.0,
        }
        for capability, count in sorted(
            counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    return {
        "days": int(days),
        "total_readings": int(total_readings),
        "servers": int(len(servers)),
        "capabilities": capabilities_out,
    }


def get_capability_coverage(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the capability coverage computation."""
    return capability_coverage(db, days=days)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add(
            McpHandshakeReading(
                capabilities={"tools": {}, "resources": {}},
                observed_at=now,
                read_date=now.date(),
                server_id="server-a",
            )
        )
        session.add(
            McpHandshakeReading(
                capabilities={"tools": {}},
                observed_at=now,
                read_date=now.date(),
                server_id="server-b",
            )
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    self_test_app = FastAPI()
    self_test_app.dependency_overrides[get_session] = override_get_session

    @self_test_app.get("/api/mcp/handshake-readings/capability-coverage")
    def capability_coverage_endpoint(
        days: int = 30,
        db: Session = Depends(get_session),
    ):
        return capability_coverage(db, days=days)

    with TestClient(self_test_app) as client:
        response = client.get(
            "/api/mcp/handshake-readings/capability-coverage",
            params={"days": 30},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_readings"] == 2
        assert payload["servers"] == 2
        capabilities = {
            item["capability"]: item["count"]
            for item in payload["capabilities"]
        }
        assert capabilities["tools"] == 2
        assert capabilities["resources"] == 1

    print("PASS")