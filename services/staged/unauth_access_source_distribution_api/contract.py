"""Acceptance self-test for the unauthenticated access source distribution API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpUnauthAccess

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(eng, checkfirst=True)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpUnauthAccess(
            server_id="srv1",
            source="scan_a",
            unauth_access="no_auth",
        )
    )
    s.add(
        McpUnauthAccess(
            server_id="srv2",
            source="scan_a",
            unauth_access="requires_auth",
        )
    )
    s.add(
        McpUnauthAccess(
            server_id="srv3",
            source="scan_b",
            unauth_access="no_auth",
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

    c = TestClient(app)
    r = c.get("/api/unauth/source-distribution")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 3, body

    sources = {item["source"]: item for item in body["sources"]}
    assert sources["scan_a"]["rows"] == 2, body
    assert sources["scan_a"]["unauth_rows"] == 1, body
    assert sources["scan_b"]["rows"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)