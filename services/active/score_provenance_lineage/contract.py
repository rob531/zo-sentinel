"""Acceptance self-test for score provenance: the real router over an in-memory SQLite."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta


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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    old, recent = now - timedelta(days=40), now - timedelta(days=2)

    def score(row_id, server_id, model, at, label="MEDIUM", axis="overall_risk"):
        return McpLlmAxisScore(id=row_id, server_id=server_id, axis_name=axis, label=label,
                               model_version=model, decision_rule_version="r1", scored_at=at)

    with testing_session() as session:
        session.add_all([
            # the registry tiers here disagree with the scores on purpose
            McpServerRegistry(server_id="rescored", name="Server One", risk_tier="CRITICAL"),
            McpServerRegistry(server_id="aged", name="Server Two", risk_tier="CRITICAL"),
            McpServerRegistry(server_id="unscored", name="Server Three", risk_tier="CRITICAL"),
            McpServerRegistry(server_id="pool", name="x402 payments", risk_tier="CRITICAL"),
            score(1, "rescored", "model-v1", old, "HIGH"),
            score(2, "rescored", "model-v1", old, "HIGH", "auth_strength"),
            score(3, "rescored", "model-v2", recent, "LOW"),
            score(4, "rescored", "probe", now, "HIGH"),
            score(5, "aged", "model-v2", old),
            score(6, "pool", "model-v2", recent, "HIGH"),
        ])
        session.commit()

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

    def get(server_id, **params):
        response = client.get("/api/scores/provenance", params={"server_id": server_id, **params})
        assert response.status_code == 200, response.text
        return response.json()

    os.environ["SERVING_FULL_MODEL_ALLOWLIST"] = "model-v1,model-v2"
    body = get("rescored")
    assert [m["model_version"] for m in body["models"]] == ["model-v2", "model-v1"], body
    assert [m["axis_count"] for m in body["models"]] == [1, 2], body
    assert body["risk_tier"] == "LOW", body        # from the served score, not the registry
    assert body["stale"] is False, body            # re-scored 2 days ago

    assert get("aged")["stale"] is True
    assert get("aged", stale_days=60)["stale"] is False

    body = get("unscored")
    assert body["models"] == [] and body["risk_tier"] is None, body

    body = get("pool")                             # labels hidden while under recalibration
    assert body["under_recalibration"] is True, body
    assert body["models"] == [] and body["risk_tier"] is None, body

    assert client.get("/api/scores/provenance", params={"server_id": "nobody"}).status_code == 404

    del os.environ["SERVING_FULL_MODEL_ALLOWLIST"]
    assert get("rescored")["models"][0]["model_version"] == "probe"
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)
