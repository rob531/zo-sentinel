"""Acceptance self-test for the handshake instructions presence API."""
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

    now = datetime.utcnow()
    long_instructions = "0123456789"

    session = TestingSession()
    session.add(
        McpHandshakeReading(
            server_id="srv1",
            observed_at=now,
            instructions="",
            read_date=now.date(),
            protocol_version="v1",
            server_name="Server One",
            server_version="1.0.0",
            init_status="ok",
            tools_status="ok",
            tool_count=0,
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv2",
            observed_at=now,
            instructions=long_instructions,
            read_date=now.date(),
            protocol_version="v1",
            server_name="Server Two",
            server_version="1.0.0",
            init_status="ok",
            tools_status="ok",
            tool_count=0,
        )
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/handshake/instructions-presence?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["with_instructions"] == 1, body
    assert body["median_instructions_len"] == len(long_instructions), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)