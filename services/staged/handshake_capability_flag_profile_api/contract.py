"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.handshake_capability_flag_profile_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(
        McpHandshakeReading(
            server_id="srv1",
            read_date=datetime.now(timezone.utc),
            protocol_version="2025-03-26",
            capabilities={"tools": {}, "logging": {}},
            tool_count=1,
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv2",
            read_date=datetime.now(timezone.utc),
            protocol_version="2025-03-26",
            capabilities={"tools": {}},
            tool_count=1,
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv3",
            read_date=datetime.now(timezone.utc),
            protocol_version="2025-03-26",
            capabilities=None,
            tool_count=0,
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/handshake/capability-flags")
    assert response.status_code == 200, response.text
    body = response.json()

    assert "capabilities" in body, body
    assert body["readings_scanned"] == 3, body
    assert body["readings_without_capabilities"] == 1, body
    tools = next(
        (item for item in body["capabilities"] if item["key"] == "tools"),
        None,
    )
    assert tools is not None, body
    assert tools["readings"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)