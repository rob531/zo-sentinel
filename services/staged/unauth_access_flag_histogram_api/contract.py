"""Contract acceptance test for the unauthenticated-access histogram API."""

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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpUnauthAccess(
                server_id="srv1",
                url="https://one.example/mcp",
                unauth_access="yes",
                source="primary",
            ),
            McpUnauthAccess(
                server_id="srv2",
                url="https://two.example/mcp",
                unauth_access="yes",
                source="primary",
            ),
            McpUnauthAccess(
                server_id="srv3",
                url="https://three.example/mcp",
                unauth_access=None,
                source="primary",
            ),
            McpUnauthAccess(
                server_id="srv4",
                url="https://four.example/mcp",
                unauth_access="no",
                source="secondary",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/unauth-access/flag-histogram")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 4, body
    assert sum(bucket["rows"] == 2 for bucket in body["buckets"]) == 1, body
    assert any(
        bucket["flag"] is None and bucket["rows"] == 1
        for bucket in body["buckets"]
    ), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)