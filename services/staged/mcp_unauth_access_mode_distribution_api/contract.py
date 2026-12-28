"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script exits 0 and prints PASS.
"""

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

    # In‑memory SQLite engine
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Seed data: 4 rows, 2 sources, 2 unauth_access modes
    sess = TestingSession()
    sess.add_all([
        McpUnauthAccess(
            server_id="srv1",
            url="http://example.com/1",
            unauth_access="modeA",
            source="src1",
        ),
        McpUnauthAccess(
            server_id="srv2",
            url="http://example.com/2",
            unauth_access="modeA",
            source="src2",
        ),
        McpUnauthAccess(
            server_id="srv3",
            url="http://example.com/3",
            unauth_access="modeB",
            source="src1",
        ),
        McpUnauthAccess(
            server_id="srv4",
            url="http://example.com/4",
            unauth_access="modeB",
            source="src2",
        ),
    ])
    sess.commit()
    sess.close()

    # Dependency override yielding a fresh session per request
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
    response = client.get("/api/unauth/access-mode-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    # Expected schema checks
    assert isinstance(body, dict), body
    assert "total" in body and isinstance(body["total"], int), body
    assert "by_mode" in body and isinstance(body["by_mode"], list), body

    # Business logic checks
    assert body["total"] == 4, body
    summed = sum(mode.get("count", 0) for mode in body["by_mode"])
    assert summed == 4, f"sum of mode counts {summed} != 4"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)