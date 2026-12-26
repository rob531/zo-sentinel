from __future__ import annotations

import sys
from datetime import datetime, timedelta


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

    now = datetime.utcnow()
    yesterday = now - timedelta(days=1)

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            server_id="srv-1",
            protocol_version="2024-11-05",
            capabilities={"streaming": True, "resources": True},
            tool_count=3,
            www_auth="Bearer token",
            observed_at=yesterday,
            read_date=yesterday,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-2",
            protocol_version="2025-03-26",
            capabilities={"streaming": True},
            tool_count=5,
            www_auth=None,
            observed_at=now,
            read_date=now,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-3",
            protocol_version="2025-03-26",
            capabilities={"resources": True, "tools": True},
            tool_count=8,
            www_auth="Bearer token",
            observed_at=now,
            read_date=now,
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
    response = client.get("/api/handshake/capability-profile?days=2")
    assert response.status_code == 200, response.text
    body = response.json()

    assert len(body["protocol_versions"]) >= 2, body
    capabilities = {
        item["capability"]: item["count"]
        for item in body["capability_frequency"]
    }
    assert capabilities.get("streaming") == 2, body
    assert 0 <= body["www_auth_coverage"]["ratio"] <= 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)