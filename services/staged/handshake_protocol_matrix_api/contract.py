"""Acceptance self-test for the handshake protocol matrix API."""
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
    from app.models import Base, McpHandshakeReading

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id="srv-1",
                read_date=datetime(2025, 1, 1),
                init_status=1,
                tools_status=1,
                protocol_version="1.0",
                tool_count=3,
            ),
            McpHandshakeReading(
                id=2,
                server_id="srv-2",
                read_date=datetime(2025, 1, 1),
                init_status=1,
                tools_status=1,
                protocol_version="1.0",
                tool_count=5,
            ),
            McpHandshakeReading(
                id=3,
                server_id="srv-3",
                read_date=datetime(2025, 1, 1),
                init_status=0,
                tools_status=1,
                protocol_version="2.0",
                tool_count=7,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/handshake/protocol-matrix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_readings"] == 3, body
    assert len(body["versions"]) == 2, body

    versions = {item["protocol_version"]: item for item in body["versions"]}
    assert versions["2.0"]["init_ok"] == 0, body
    assert versions["1.0"]["init_ok"] >= 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)