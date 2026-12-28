"""Acceptance self-test for registry_risk_tier_trust_mismatch_api."""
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
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-consistent-high",
                name="Consistent High",
                risk_tier="HIGH",
                trust_score=70,
                verdict="APPROVED",
            ),
            McpServerRegistry(
                server_id="srv-consistent-low",
                name="Consistent Low",
                risk_tier="LOW",
                trust_score=20,
                verdict="APPROVED",
            ),
            McpServerRegistry(
                server_id="srv-mismatch-low",
                name="Mismatch Low",
                risk_tier="HIGH",
                trust_score=20,
                verdict="REVIEW",
            ),
            McpServerRegistry(
                server_id="srv-mismatch-critical",
                name="Mismatch Critical",
                risk_tier="LOW",
                trust_score=90,
                verdict="BLOCKED",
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
    response = client.get("/api/registry/tier-trust-mismatch")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["mismatch_count"] == 2, body
    sample_ids = {sample["server_id"] for sample in body["samples"]}
    assert "srv-mismatch-low" in sample_ids, body
    assert "srv-mismatch-critical" in sample_ids, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)