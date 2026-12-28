"""Contract self-test for the MCP tool snapshot SHA-256 duplicate API."""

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
    from app.models import Base, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    now = datetime.utcnow()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="server-a",
                read_date=now,
                tool_name="shared_tool",
                tool_sha256="shared-hash",
                source="test",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-b",
                read_date=now,
                tool_name="shared_tool",
                tool_sha256="shared-hash",
                source="test",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-c",
                read_date=now,
                tool_name="unique_tool",
                tool_sha256="unique-hash",
                source="test",
                observed_at=now,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/mcp/tool-snapshot/sha256-duplicates")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["duplicate_count"] == 1, body
    assert body["servers_affected"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)