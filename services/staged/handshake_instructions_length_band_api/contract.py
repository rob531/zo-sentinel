"""Acceptance self-test for the handshake instructions length band API."""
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
    session.add(
        McpHandshakeReading(
            id=1,
            read_date=date(2024, 1, 1),
            server_id="srv-null",
            instructions=None,
            tool_count=0,
        )
    )
    session.add(
        McpHandshakeReading(
            id=2,
            read_date=date(2024, 1, 1),
            server_id="srv-short",
            instructions="short instructions",
            tool_count=2,
        )
    )
    session.add(
        McpHandshakeReading(
            id=3,
            read_date=date(2024, 1, 1),
            server_id="srv-long",
            instructions="x" * 2501,
            tool_count=4,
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
    response = client.get("/api/handshake/instructions-length-band?limit=500")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert body["total_chars"] == len("short instructions") + 2501, body

    none_band = next((band for band in body["bands"] if band["band"] == "none"), None)
    assert none_band is not None, body
    assert none_band["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)