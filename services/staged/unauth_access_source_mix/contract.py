"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs a hermetic test of the `unauth_access_source_mix` service by creating an
in‑memory SQLite database, seeding it with sample data, overriding the app's
database dependency, and exercising the GET /api/unauth/source-mix endpoint.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    """Execute the self‑test.

    Returns:
        True if all assertions pass.
    """
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Application data layer
    from app.db import get_session
    from app.models import Base, McpUnauthAccess

    # Service router
    from .router import router

    # --------------------------------------------------------------------- #
    # Set up an in‑memory SQLite database and create the required tables.
    # --------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # --------------------------------------------------------------------- #
    # Seed the database with four rows spanning two sources and two classes.
    # --------------------------------------------------------------------- #
    now = datetime.utcnow()
    seed = [
        McpUnauthAccess(
            server_id="srv1",
            url="https://example.com/1",
            unauth_access="classX",
            source="sourceA",
            updated_at=now - timedelta(days=1),
        ),
        McpUnauthAccess(
            server_id="srv2",
            url="https://example.com/2",
            unauth_access="classY",
            source="sourceA",
            updated_at=now - timedelta(days=2),
        ),
        McpUnauthAccess(
            server_id="srv3",
            url="https://example.com/3",
            unauth_access="classX",
            source="sourceB",
            updated_at=now - timedelta(days=3),
        ),
        McpUnauthAccess(
            server_id="srv4",
            url="https://example.com/4",
            unauth_access="classY",
            source="sourceB",
            updated_at=now - timedelta(days=4),
        ),
    ]

    sess = TestingSession()
    sess.add_all(seed)
    sess.commit()
    sess.close()

    # --------------------------------------------------------------------- #
    # Dependency override that yields a fresh session per request.
    # --------------------------------------------------------------------- #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # --------------------------------------------------------------------- #
    # Build a FastAPI app, mount the router, and apply the override.
    # --------------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # --------------------------------------------------------------------- #
    # Exercise the endpoint via TestClient.
    # --------------------------------------------------------------------- #
    client = TestClient(app)
    response = client.get("/api/unauth/source-mix")
    assert response.status_code == 200, response.text
    body = response.json()

    # --------------------------------------------------------------------- #
    # Assertions matching the contract specification.
    # --------------------------------------------------------------------- #
    assert body.get("total_servers") == 4, body
    assert isinstance(body.get("by_source"), list) and len(body["by_source"]) == 2, body
    assert isinstance(body.get("by_class"), list) and len(body["by_class"]) == 2, body
    limit = 20  # default limit defined by the service
    top_servers = body.get("top_servers", [])
    assert isinstance(top_servers, list) and len(top_servers) <= limit, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)