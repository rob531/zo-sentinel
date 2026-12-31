"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.score_model_version_divergence_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    scored_at = datetime.utcnow()
    row_id = 1

    for server_id, versions in (
        ("srv-consistent", ["m1"] * 7),
        ("srv-divergent", ["m1", "m1", "m1", "m1", "m1", "m1", "m2"]),
    ):
        for index, model_version in enumerate(versions):
            s.add(
                McpLlmAxisScore(
                    id=row_id,
                    server_id=server_id,
                    axis_name=f"axis_{index}",
                    model_version=model_version,
                    decision_rule_version="r1",
                    adapter_sha256="a1",
                    scored_at=scored_at - timedelta(days=1),
                )
            )
            row_id += 1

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
    response = client.get("/api/scores/model-version-divergence", params={"days": 30})
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert body["servers_scored"] == 2, body
    assert body["divergent_servers"] == 1, body
    assert body["divergence_rate"] == 0.5, body
    assert body["examples"], body
    assert body["examples"][0]["server_id"] == "srv-divergent", body
    assert body["examples"][0]["model_versions"] == ["m1", "m2"], body
    assert body["examples"][0]["rule_versions"] == ["r1"], body
    assert body["examples"][0]["adapter_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)