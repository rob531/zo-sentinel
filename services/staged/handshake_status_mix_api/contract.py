"""Contract acceptance self-test for the handshake status mix API."""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone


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
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    observed_at = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-1",
            read_date=date.today(),
            init_status=200,
            tools_status=200,
            protocol_version="2024-11-05",
            server_name="Server One",
            server_version="1.0.0",
            tool_count=4,
            tools_sha256="sha256-one",
            source="contract",
            observed_at=observed_at,
        )
    )
    s.add(
        McpHandshakeReading(
            id=2,
            server_id="srv-2",
            read_date=date.today(),
            init_status=200,
            tools_status=200,
            protocol_version="2025-03-26",
            server_name="Server Two",
            server_version="2.0.0",
            tool_count=7,
            tools_sha256="sha256-two",
            source="contract",
            observed_at=observed_at,
        )
    )
    s.add(
        McpHandshakeReading(
            id=3,
            server_id="srv-3",
            read_date=date.today(),
            init_status=500,
            tools_status=500,
            protocol_version="2025-03-26",
            server_name="Server Three",
            server_version="3.0.0",
            tool_count=0,
            tools_sha256="sha256-three",
            source="contract",
            observed_at=observed_at,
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

    client = TestClient(app)
    response = client.get("/api/handshake/status-mix")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_readings"] == 3, body
    assert body["init_status"].get("200") == 2, body
    assert body["init_status"].get("500") == 1, body
    assert len(body["protocol_versions"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)