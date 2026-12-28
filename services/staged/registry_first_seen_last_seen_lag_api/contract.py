"""Acceptance self-test for the registry first-seen/last-seen lag API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime(2024, 1, 31, 12, 0, 0)
    seeded = [
        McpServerRegistry(
            server_id="lag-srv-1",
            name="lag server 1",
            first_seen=now - timedelta(days=40),
            last_seen=now - timedelta(days=40),
        ),
        McpServerRegistry(
            server_id="lag-srv-2",
            name="lag server 2",
            first_seen=now - timedelta(days=60),
            last_seen=now - timedelta(days=20),
        ),
        McpServerRegistry(
            server_id="lag-srv-3",
            name="lag server 3",
            first_seen=now - timedelta(days=10),
            last_seen=now - timedelta(days=5),
        ),
        McpServerRegistry(
            server_id="lag-srv-4",
            name="lag server 4",
            first_seen=now - timedelta(days=3),
            last_seen=now - timedelta(days=1),
        ),
        McpServerRegistry(
            server_id="lag-srv-5",
            name="lag server 5",
            first_seen=now - timedelta(hours=2),
            last_seen=now - timedelta(hours=1),
        ),
        McpServerRegistry(
            server_id="lag-srv-6",
            name="lag server 6",
            first_seen=now - timedelta(days=1),
            last_seen=now - timedelta(minutes=30),
        ),
    ]

    session = testing_session()
    try:
        session.add_all(seeded)
        session.commit()
    finally:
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
    response = client.get("/api/registry/first-seen-last-seen-lag")
    assert response.status_code == 200, response.text

    body = response.json()
    bands = body["bands"]
    assert body["total"] == len(seeded), body
    assert sum(item["count"] for item in bands) == body["total"], body

    over_30d = next(item["count"] for item in bands if item["band"] == "over_30d")
    assert over_30d == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)