"""Acceptance self-test for the handshake capabilities coverage API."""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(McpServerRegistry(server_id="srv_1", name="Server One", risk_tier="HIGH"))
    s.add(McpServerRegistry(server_id="srv_2", name="Server Two", risk_tier="MEDIUM"))
    s.add(McpServerRegistry(server_id="srv_3", name="Server Three", risk_tier="LOW"))

    observed_at = datetime(2026, 12, 27, 0, 0, 0)
    read_date = datetime(2026, 12, 27, 0, 0, 0)
    s.add(
        McpHandshakeReading(
            id=1,
            server_id="srv_1",
            server_name="Server One",
            capabilities={"tools": {}},
            observed_at=observed_at,
            read_date=read_date,
        )
    )
    s.add(
        McpHandshakeReading(
            id=2,
            server_id="srv_2",
            server_name="Server Two",
            capabilities={"tools": {}},
            observed_at=observed_at,
            read_date=read_date,
        )
    )
    s.add(
        McpHandshakeReading(
            id=3,
            server_id="srv_3",
            server_name="Server Three",
            capabilities=None,
            observed_at=observed_at,
            read_date=read_date,
        )
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/handshake/capabilities-coverage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "capability_keys" in body, body
    tools = next((item for item in body["capability_keys"] if item["key"] == "tools"), None)
    assert tools is not None, body
    assert tools["server_count"] == 2, body
    assert body["servers_without_capabilities"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)