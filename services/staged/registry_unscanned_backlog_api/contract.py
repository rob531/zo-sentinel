from __future__ import annotations

import sys
from datetime import datetime, timezone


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

    session = TestingSession()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="unscanned-1",
                    name="Unscanned Server",
                    registry_source="github",
                    risk_tier="HIGH",
                    last_scanned=None,
                    scan_count=1,
                ),
                McpServerRegistry(
                    server_id="zero-scan-1",
                    name="Zero Scan Server",
                    registry_source="github",
                    risk_tier="LOW",
                    last_scanned=datetime(2025, 1, 1, tzinfo=timezone.utc),
                    scan_count=0,
                ),
                McpServerRegistry(
                    server_id="scanned-1",
                    name="Scanned Server",
                    registry_source="github",
                    risk_tier="LOW",
                    last_scanned=datetime(2025, 1, 2, tzinfo=timezone.utc),
                    scan_count=1,
                ),
            ]
        )
        session.commit()
    finally:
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

    client = TestClient(app)
    response = client.get("/api/registry/unscanned-backlog")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 2, body
    server_ids = {server["server_id"] for server in body["servers"]}
    assert "scanned-1" not in server_ids, body
    assert "unscanned-1" in server_ids, body
    assert "zero-scan-1" in server_ids, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)