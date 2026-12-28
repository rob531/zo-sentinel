"""Acceptance self-test for server_registry_assessment_lag_api."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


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

    now = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="assessment-lag-fresh",
                name="Fresh",
                registry_source="test",
                risk_tier="LOW",
                verdict="PASS",
                last_assessed=now - timedelta(hours=2),
            ),
            McpServerRegistry(
                server_id="assessment-lag-stale",
                name="Stale",
                registry_source="test",
                risk_tier="MEDIUM",
                verdict="WARN",
                last_assessed=now - timedelta(hours=100),
            ),
            McpServerRegistry(
                server_id="assessment-lag-expired",
                name="Expired",
                registry_source="test",
                risk_tier="HIGH",
                verdict="FAIL",
                last_assessed=now - timedelta(hours=400),
            ),
            McpServerRegistry(
                server_id="assessment-lag-never",
                name="Never assessed",
                registry_source="test",
                risk_tier="LOW",
                verdict="UNKNOWN",
                last_assessed=None,
            ),
        ]
    )
    session.commit()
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
    response = client.get("/api/registry/assessment-lag")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 4, body
    assert body["never_assessed"] == 1, body
    assert sum(band["count"] for band in body["bands"]) == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)