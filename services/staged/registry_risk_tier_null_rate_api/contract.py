"""Acceptance self-test for registry_risk_tier_null_rate_api."""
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(McpServerRegistry(
        server_id="srv1",
        name="Tiered A",
        registry_source="source_a",
        risk_tier="HIGH",
    ))
    s.add(McpServerRegistry(
        server_id="srv2",
        name="Tiered B",
        registry_source="source_b",
        risk_tier="LOW",
    ))
    s.add(McpServerRegistry(
        server_id="srv3",
        name="Untiered A",
        registry_source="source_a",
        risk_tier=None,
    ))
    s.add(McpServerRegistry(
        server_id="srv4",
        name="Untiered B",
        registry_source="source_b",
        risk_tier=None,
    ))
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/registry/risk-tier-null-rate")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["untiered"] == 2, body
    assert body["null_rate"] == 50.0, body
    assert len(body["by_source"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)