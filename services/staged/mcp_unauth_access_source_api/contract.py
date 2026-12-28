"""Acceptance self-test for the MCP unauthenticated-access sources service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpUnauthAccess

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpUnauthAccess(
                server_id="srv1",
                source="scanner",
                unauth_access="allowed",
                url="https://srv1.example/mcp",
            ),
            McpUnauthAccess(
                server_id="srv2",
                source="scanner",
                unauth_access="denied",
                url="https://srv2.example/mcp",
            ),
            McpUnauthAccess(
                server_id="srv3",
                source="manual",
                unauth_access=None,
                url="https://srv3.example/mcp",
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
    response = client.get("/api/mcp/unauth-access/sources")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body

    by_source = {entry["source"]: entry for entry in body["by_source"]}
    assert "scanner" in by_source, body
    assert "manual" in by_source, body
    assert by_source["scanner"]["findings"] == 2, body
    assert by_source["scanner"]["servers"] == 2, body
    assert by_source["manual"]["findings"] == 1, body
    assert by_source["manual"]["servers"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)