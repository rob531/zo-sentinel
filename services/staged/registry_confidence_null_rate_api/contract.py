"""Acceptance self-test for registry_confidence_null_rate_api."""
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
    session.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    session.add(
        McpServerRegistry(
            server_id="srv2",
            name="B",
            risk_tier="HIGH",
            confidence=0.8,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv3",
            name="C",
            risk_tier="LOW",
            confidence=0.4,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv4",
            name="D",
            risk_tier="LOW",
            confidence=0.6,
        )
    )
    session.commit()
    session.close()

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
    response = client.get("/api/registry/confidence-null-rate")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["servers_total"] == 4, body
    assert body["overall_null_rate"] == 0.25, body

    tiers = {tier["risk_tier"]: tier for tier in body["tiers"]}
    assert tiers["HIGH"]["servers"] == 2, body
    assert tiers["HIGH"]["null_confidence"] == 1, body
    assert tiers["HIGH"]["null_rate"] == 0.5, body
    assert tiers["HIGH"]["mean_confidence"] == 0.8, body
    assert tiers["LOW"]["null_confidence"] == 0, body
    assert tiers["LOW"]["null_rate"] == 0.0, body
    assert tiers["LOW"]["mean_confidence"] == 0.5, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)