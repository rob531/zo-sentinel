"""Acceptance self-test for the scan_backlog_by_source service."""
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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = testing_session()
    session.add(
        McpServerRegistry(
            server_id="backlog-never-scanned",
            name="Never scanned",
            registry_source="github",
            risk_tier="HIGH",
            last_scanned=None,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="backlog-stale",
            name="Stale",
            registry_source="npm",
            risk_tier="LOW",
            last_scanned=now - timedelta(days=31),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="backlog-fresh-github",
            name="Fresh GitHub",
            registry_source="github",
            risk_tier="HIGH",
            last_scanned=now - timedelta(days=1),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="backlog-fresh-npm",
            name="Fresh npm",
            registry_source="npm",
            risk_tier="LOW",
            last_scanned=now - timedelta(days=5),
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry/scan-backlog?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert body["backlog_total"] == 2, body
    assert sum(
        item.get("never_scanned_count", 0) for item in body["by_source"]
    ) == 1, body
    assert isinstance(body["by_tier"], dict), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)