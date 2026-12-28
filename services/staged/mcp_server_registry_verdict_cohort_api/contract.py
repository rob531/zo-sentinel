"""Acceptance self-test for the MCP server registry verdict cohort API."""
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
    session.add(
        McpServerRegistry(
            server_id="srv-1",
            name="Alpha",
            verdict="approved",
            risk_tier="high",
            registry_source="catalog",
            last_seen=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-2",
            name="Beta",
            verdict="approved",
            risk_tier="high",
            registry_source="catalog",
            last_seen=datetime(2024, 1, 2, tzinfo=timezone.utc),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-3",
            name="Gamma",
            verdict="flagged",
            risk_tier="low",
            registry_source="catalog",
            last_seen=datetime(2024, 1, 3, tzinfo=timezone.utc),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-4",
            name="Delta",
            verdict=None,
            risk_tier="low",
            registry_source="catalog",
            last_seen=datetime(2024, 1, 4, tzinfo=timezone.utc),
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

    client = TestClient(app)
    response = client.get("/api/registry/verdict-cohort")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 4, body

    verdict_cohorts = body["verdict_cohorts"]
    approved = next(
        (cohort for cohort in verdict_cohorts if cohort["verdict"] == "approved"),
        None,
    )
    assert approved is not None, body
    assert approved["count"] == 2, body

    unknown = next(
        (cohort for cohort in verdict_cohorts if cohort["verdict"] == "unknown"),
        None,
    )
    assert unknown is not None, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)