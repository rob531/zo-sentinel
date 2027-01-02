"""Acceptance self-test for the registry trust-verdict crosstab service."""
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

    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="crosstab-srv-1",
                name="Crosstab Server 1",
                registry_source="github",
                trust_score=10,
                verdict="approved",
                verdict_reasoning="Low trust score.",
                confidence=0.80,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="crosstab-srv-2",
                name="Crosstab Server 2",
                registry_source="github",
                trust_score=30,
                verdict="rejected",
                verdict_reasoning="Below the acceptable trust threshold.",
                confidence=0.60,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="crosstab-srv-3",
                name="Crosstab Server 3",
                registry_source="npm",
                trust_score=50,
                verdict="approved",
                verdict_reasoning="Moderate trust score.",
                confidence=0.70,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="crosstab-srv-4",
                name="Crosstab Server 4",
                registry_source="npm",
                trust_score=90,
                verdict="rejected",
                verdict_reasoning="Review required.",
                confidence=0.90,
                risk_tier="HIGH",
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
    response = client.get("/api/registry/trust-verdict-crosstab")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["totals"]["servers"] == 4, body
    assert sum(item["count"] for item in body["crosstab"]) == 4, body
    assert any(
        item["band"] and item["verdict"] and item["count"] > 0
        for item in body["crosstab"]
    ), body
    assert all(
        "mean_trust_score" in item for item in body["by_risk_tier"]
    ), body
    assert len(body["by_source"]) == 2, body
    assert sum(item["count"] for item in body["by_source"]) == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)