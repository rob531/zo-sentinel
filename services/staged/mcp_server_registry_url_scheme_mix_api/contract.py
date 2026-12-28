"""Acceptance self-test for the staged MCP registry URL scheme mix API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="url-1", url="https://one.example"))
    session.add(McpServerRegistry(server_id="url-2", url="https://two.example"))
    session.add(McpServerRegistry(server_id="url-3", url="http://three.example"))
    session.add(McpServerRegistry(server_id="url-4", url="wss://four.example"))
    session.add(McpServerRegistry(server_id="url-5", url="ws://five.example"))
    session.add(McpServerRegistry(server_id="url-6", url=None))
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
    response = client.get("/api/registry/url-scheme-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    buckets = {item["scheme"]: item for item in body["buckets"]}
    assert body["total"] == 6, body
    assert buckets["https"]["count"] == 2, body
    assert buckets["https"]["distinct_servers"] == 2, body
    assert body["missing_url_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)