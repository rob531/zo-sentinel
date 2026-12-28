"""Acceptance self-test for the registry risk-tier/verdict matrix service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="matrix-contract-1",
                risk_tier="TIER_ONE",
                verdict="VERDICT_ONE",
            ),
            McpServerRegistry(
                server_id="matrix-contract-2",
                risk_tier="TIER_ONE",
                verdict="VERDICT_ONE",
            ),
            McpServerRegistry(
                server_id="matrix-contract-3",
                risk_tier="TIER_TWO",
                verdict="VERDICT_TWO",
            ),
            McpServerRegistry(
                server_id="matrix-contract-4",
                risk_tier=None,
                verdict="VERDICT_ONE",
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

    client = TestClient(app)
    response = client.get("/api/registry/risk-tier-verdict-matrix")
    assert response.status_code == 200, response.text

    body = response.json()
    rows = body["rows"]
    assert len(rows) >= 3, body
    assert body["totals"]["servers"] == 4, body
    assert body["totals"]["cells"] == len(rows), body
    assert body.get("generated_at"), body

    known_cell = next(
        row
        for row in rows
        if row["risk_tier"] == "TIER_ONE" and row["verdict"] == "VERDICT_ONE"
    )
    assert known_cell["count"] == 2, body

    unset_cell = next(
        row for row in rows if row["risk_tier"] == "UNSET" and row["verdict"] == "VERDICT_ONE"
    )
    assert unset_cell["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)