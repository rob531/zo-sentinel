"""contract.py -- acceptance self-test for handshake_capabilities_key_api."""
from __future__ import annotations

import sys
from datetime import date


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
    try:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="srv1",
                    read_date=date.today(),
                    capabilities={"tools": {}, "prompts": {}},
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="srv2",
                    read_date=date.today(),
                    capabilities={"tools": {}},
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="srv3",
                    read_date=date.today(),
                    capabilities=None,
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_session

    client = TestClient(application)
    response = client.get("/api/handshake/capability-keys?days=30")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["days"] == 30, body
    assert body["rows_scanned"] == 3, body
    assert body["empty_capabilities"] == 1, body

    tools = next(item for item in body["keys"] if item["capability"] == "tools")
    assert tools["count"] == 2, body
    assert tools["server_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)