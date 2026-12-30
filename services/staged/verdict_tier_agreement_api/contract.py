"""Acceptance self-test for the verdict-tier agreement API."""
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
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="agreement-1",
                verdict="LEGACY_A",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="agreement-2",
                verdict="LEGACY_A",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="agreement-3",
                verdict="LEGACY_B",
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="agreement-4",
                verdict="LEGACY_C",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="agreement-5",
                verdict="LEGACY_C",
                risk_tier=None,
            ),
        ]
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
    response = client.get("/api/registry/verdict-tier-agreement")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_servers"] == 5, body
    assert any(
        pair["verdict"] == "LEGACY_A"
        and pair["risk_tier"] == "HIGH"
        and pair["count"] == 2
        for pair in body["pairs"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)