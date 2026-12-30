"""Acceptance self-test for the handshake instructions profile API."""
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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    now = datetime.utcnow()
    session = testing_session()
    try:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-with-long-instructions",
                    read_date=now,
                    observed_at=now,
                    instructions="x" * 5000,
                    server_name="Long Instructions Server",
                    server_version="1.0.0",
                    protocol_version="2025-03-26",
                    tool_count=3,
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-without-instructions",
                    read_date=now,
                    observed_at=now,
                    instructions=None,
                    server_name="No Instructions Server",
                    server_version="1.0.0",
                    protocol_version="2025-03-26",
                    tool_count=1,
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/handshake/instructions")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["servers_total"] == 2, body
    assert body["servers_with_instructions"] == 1, body

    long_servers = body["long_instruction_servers"]
    long_server = next(
        (
            item
            for item in long_servers
            if item["server_id"] == "server-with-long-instructions"
        ),
        None,
    )
    assert long_server is not None, body
    assert long_server["chars"] == 5000, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)