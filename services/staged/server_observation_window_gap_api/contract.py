"""Acceptance self-test for the server observation-window gap API."""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="observation-same-day",
                first_seen=datetime(2025, 1, 1, 12, 0, 0),
                last_seen=datetime(2025, 1, 1, 12, 0, 0),
            ),
            McpServerRegistry(
                server_id="observation-ten-day",
                first_seen=datetime(2025, 1, 1, 12, 0, 0),
                last_seen=datetime(2025, 1, 11, 12, 0, 0),
            ),
            McpServerRegistry(
                server_id="observation-thirty-day",
                first_seen=datetime(2025, 1, 1, 12, 0, 0),
                last_seen=datetime(2025, 1, 31, 12, 0, 0),
            ),
        ]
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
    route_paths = [getattr(route, "path", "") for route in router.routes]
    include_prefix = "" if any(path.startswith("/api/") for path in route_paths) else "/api"
    app.include_router(router, prefix=include_prefix)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/registry/observation-window")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["summary"]["total_servers"] == 3, body
    assert isinstance(body["generated_at"], str), body
    assert isinstance(body["buckets"], list), body
    assert isinstance(body["servers"], list), body

    same_day = next(
        server
        for server in body["servers"]
        if server["server_id"] == "observation-same-day"
    )
    assert same_day["gap_days"] == 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)