"""Acceptance self-test for model_p_top_tier_divergence."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore, McpServerRegistry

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
                server_id="aligned-server",
                name="Aligned Server",
                registry_source="contract",
                trust_score=80,
                risk_tier="HIGH",
                verdict="trusted",
            ),
            McpServerRegistry(
                server_id="divergent-server",
                name="Divergent Server",
                registry_source="contract",
                trust_score=50,
                risk_tier="MEDIUM",
                verdict="review",
            ),
            McpServerRegistry(
                server_id="unscored-server",
                name="Unscored Server",
                registry_source="contract",
                trust_score=90,
                risk_tier="HIGH",
                verdict="trusted",
            ),
            McpLlmAxisScore(
                id=1,
                server_id="aligned-server",
                axis_name="overall_risk",
                model_version="contract-test",
                p_top=0.80,
                p_critical=0.10,
                p_danger=0.10,
            ),
            McpLlmAxisScore(
                id=2,
                server_id="divergent-server",
                axis_name="overall_risk",
                model_version="contract-test",
                p_top=0.90,
                p_critical=0.80,
                p_danger=0.60,
            ),
        ]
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
    response = client.get("/api/axis/trust-vs-model-divergence")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["assessed_servers"] == 2, body
    assert body["divergent_servers"] == 1, body
    assert body["top_divergent"], body
    assert body["top_divergent"][0]["server_id"] == "divergent-server", body
    assert isinstance(body["top_divergent"][0]["gap"], float), body
    assert body["top_divergent"][0]["gap"] > 0, body
    assert isinstance(body["divergent_ratio"], float), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)