"""Contract acceptance self-test for handshake_instruction_length_bands_api."""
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
                server_id="srv-empty-null",
                instructions=None,
                capabilities=None,
                tool_count=0,
                read_date=datetime(2024, 1, 1),
            ),
            McpHandshakeReading(
                id=2,
                server_id="srv-empty-string",
                instructions="",
                capabilities=None,
                tool_count=0,
                read_date=datetime(2024, 1, 1),
            ),
            McpHandshakeReading(
                id=3,
                server_id="srv-short",
                instructions="x" * 100,
                capabilities=None,
                tool_count=0,
                read_date=datetime(2024, 1, 1),
            ),
            McpHandshakeReading(
                id=4,
                server_id="srv-long",
                instructions="y" * 3000,
                capabilities=None,
                tool_count=0,
                read_date=datetime(2024, 1, 1),
            ),
        ]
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
    response = client.get("/api/handshake/instruction-length-bands")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 4, body
    assert sum(band["count"] for band in body["bands"]) == 4, body
    empty = next(band for band in body["bands"] if band["band"] == "empty")
    assert empty["count"] == 2, body
    assert body["longest"]["length"] == 3000, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)