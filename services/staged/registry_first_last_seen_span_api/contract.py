"""Acceptance self-test for the registry first/last-seen span API."""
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
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="span-srv-0",
                first_seen=now,
                last_seen=now,
            ),
            McpServerRegistry(
                server_id="span-srv-3",
                first_seen=now - timedelta(days=3),
                last_seen=now,
            ),
            McpServerRegistry(
                server_id="span-srv-15",
                first_seen=now - timedelta(days=20),
                last_seen=now - timedelta(days=5),
            ),
            McpServerRegistry(
                server_id="span-srv-100",
                first_seen=now - timedelta(days=200),
                last_seen=now - timedelta(days=100),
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
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/registry/seen-span")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_servers"] == 4, body

        bands = {str(item["band"]): item["count"] for item in body["bands"]}
        assert bands.get("0") == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)