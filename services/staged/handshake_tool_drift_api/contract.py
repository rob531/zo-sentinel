"""Contract acceptance self-test for handshake_tool_drift_api."""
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
    from app.models import Base, McpHandshakeReading, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    s = TestingSession()
    s.add(
        McpHandshakeReading(
            server_id="srv-drift",
            read_date=now,
            tool_count=2,
            tools_sha256="drift-hash",
            protocol_version="2024-11-05",
            observed_at=now,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-match",
            read_date=now,
            tool_count=2,
            tools_sha256="match-hash",
            protocol_version="2024-11-05",
            observed_at=now,
        )
    )
    s.add(
        McpToolListSnapshot(
            server_id="srv-drift",
            read_date=now,
            tool_name="tool-a",
            observed_at=now,
        )
    )
    s.add(
        McpToolListSnapshot(
            server_id="srv-match",
            read_date=now,
            tool_name="tool-a",
            observed_at=now,
        )
    )
    s.add(
        McpToolListSnapshot(
            server_id="srv-match",
            read_date=now,
            tool_name="tool-b",
            observed_at=now,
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
    response = client.get("/api/handshake/tool-drift")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["summary"]["with_drift"] == 1, body
    drifted = [
        item for item in body["drifted"] if item["server_id"] == "srv-drift"
    ]
    assert len(drifted) == 1, body
    assert drifted[0]["observed_tool_count"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)