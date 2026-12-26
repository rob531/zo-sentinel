"""Contract acceptance self-test for handshake_tools_status_distribution_api."""
from __future__ import annotations

import sys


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
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(McpHandshakeReading(read_date="2024-01-01", server_id="srv1", tools_status=0))
    session.add(McpHandshakeReading(read_date="2024-01-01", server_id="srv2", tools_status=0))
    session.add(McpHandshakeReading(read_date="2024-01-01", server_id="srv3", tools_status=0))
    session.add(McpHandshakeReading(read_date="2024-01-01", server_id="srv4", tools_status=1))
    session.commit()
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
    response = client.get("/api/handshake/tools-status-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body

    buckets = body["buckets"]
    status_zero = next(bucket for bucket in buckets if bucket["tools_status"] == 0)
    assert status_zero["count"] == 3, body
    assert status_zero["share"] == 0.75, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)