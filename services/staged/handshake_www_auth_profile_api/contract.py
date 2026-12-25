"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run: python -m services.staged.handshake_www_auth_profile_api.contract
"""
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            server_id="srv1",
            read_date=date(2025, 1, 1),
            www_auth='Bearer realm="x"',
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv2",
            read_date=date(2025, 1, 1),
            www_auth=None,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv3",
            read_date=date(2025, 1, 1),
            www_auth="Basic",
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
    response = client.get("/api/handshake/www-auth-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert body["with_auth"] == 2, body
    assert body["without_auth"] == 1, body
    assert isinstance(body["coverage_pct"], float), body
    assert isinstance(body["buckets"], list), body
    assert {bucket["bucket"] for bucket in body["buckets"]} == {
        "absent",
        "empty",
        "bearer",
        "basic",
        "oauth",
        "other",
    }, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)