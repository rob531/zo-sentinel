"""Acceptance self-test for the staged MCP server registry verdict rollup API."""
from __future__ import annotations

import sys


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
            server_id="srv1",
            name="Trusted server one",
            registry_source="acceptance",
            verdict="TRUSTED_GENERAL",
            risk_tier="TRUSTED_GENERAL",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv2",
            name="Trusted server two",
            registry_source="acceptance",
            verdict="TRUSTED_GENERAL",
            risk_tier="TRUSTED_GENERAL",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv3",
            name="High-risk server",
            registry_source="acceptance",
            verdict="HIGH_RISK",
            risk_tier="HIGH_RISK",
        )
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
    response = client.get("/api/registry/verdict-rollup")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert body["by_tier"]["TRUSTED_GENERAL"] == 2, body
    assert body["unassessed"] == 0, body
    assert len(body["by_source"]) == 1, body
    assert body["by_verdict"]["TRUSTED_GENERAL"] == 2, body
    assert body["by_verdict"]["HIGH_RISK"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)