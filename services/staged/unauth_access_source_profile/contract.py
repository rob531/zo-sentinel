"""Acceptance self-test for the unauth-access source profile service."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpUnauthAccess(
            server_id="unauth-srv-1",
            source="source-a",
            unauth_access="https://example.test/a",
            url="https://example.test/server-1",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="unauth-srv-2",
            source="source-a",
            unauth_access="https://example.test/b",
            url="https://example.test/server-2",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="unauth-srv-3",
            source="source-b",
            unauth_access="https://example.test/c",
            url="https://example.test/server-3",
        )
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

    with TestClient(app) as client:
        response = client.get("/api/unauth-access/sources")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total_rows"] == 3, body
    assert body["distinct_servers"] == 3, body
    assert len(body["sources"]) == 2, body

    source_a = next(item for item in body["sources"] if item["source"] == "source-a")
    assert source_a["rows"] == 2, body
    assert abs(sum(float(item["share"]) for item in body["sources"]) - 1.0) < 1e-6, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)