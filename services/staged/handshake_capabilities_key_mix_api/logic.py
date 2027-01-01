"""logic.py -- handshake capability key mix data/computation layer."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


class CapabilityKeyCount(BaseModel):
    key: str
    count: int
    pct: float


class HandshakeCapabilitiesKeyMixResponse(BaseModel):
    total_readings: int
    keys: list[CapabilityKeyCount]


def capabilities_key_mix(db: Session) -> Dict[str, object]:
    """Count capability keys declared across all handshake readings."""
    rows = db.execute(select(McpHandshakeReading.capabilities)).scalars().all()
    total_readings = len(rows)
    counts: Dict[str, int] = {}

    for capabilities in rows:
        if not isinstance(capabilities, dict):
            continue
        for key in capabilities:
            normalized_key = str(key)
            counts[normalized_key] = counts.get(normalized_key, 0) + 1

    keys = [
        {
            "key": key,
            "count": count,
            "pct": round((count / total_readings) * 100, 2) if total_readings else 0.0,
        }
        for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    return {"total_readings": total_readings, "keys": keys}


handshake_capabilities_key_mix = capabilities_key_mix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestingSession()

    session.add_all(
        [
            McpHandshakeReading(
                server_id="server-1",
                read_date=datetime.now(timezone.utc),
                capabilities={"tools": {}, "prompts": {}},
            ),
            McpHandshakeReading(
                server_id="server-2",
                read_date=datetime.now(timezone.utc),
                capabilities={"tools": {}},
            ),
            McpHandshakeReading(
                server_id="server-3",
                read_date=datetime.now(timezone.utc),
                capabilities=None,
            ),
        ]
    )
    session.commit()

    that_app = FastAPI()

    @that_app.get(
        "/api/handshake/capabilities-key-mix",
        response_model=HandshakeCapabilitiesKeyMixResponse,
    )
    def read_capabilities_key_mix(db: Session = Depends(get_session)):
        return capabilities_key_mix(db)

    that_app.dependency_overrides[get_session] = lambda: session
    response = TestClient(that_app).get("/api/handshake/capabilities-key-mix")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_readings"] == 3
    assert any(item["key"] == "tools" and item["count"] == 2 for item in payload["keys"])
    assert all(
        payload["keys"][index]["count"] >= payload["keys"][index + 1]["count"]
        for index in range(len(payload["keys"]) - 1)
    )
    print("PASS")