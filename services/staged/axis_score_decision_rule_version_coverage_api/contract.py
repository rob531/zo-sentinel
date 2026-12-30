"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.axis_score_decision_rule_version_coverage_api.contract
"""
from __future__ import annotations

import sys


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
    s.add(
        McpLlmAxisScore(
            id=1,
            server_id="srv1",
            axis_name="axis1",
            model_version="model-1",
            decision_rule_version="v1",
        )
    )
    s.add(
        McpLlmAxisScore(
            id=2,
            server_id="srv2",
            axis_name="axis2",
            model_version="model-1",
            decision_rule_version="v1",
        )
    )
    s.add(
        McpLlmAxisScore(
            id=3,
            server_id="srv3",
            axis_name="axis3",
            model_version="model-2",
            decision_rule_version="v2",
        )
    )
    s.add(
        McpLlmAxisScore(
            id=4,
            server_id="srv4",
            axis_name="axis4",
            model_version="model-2",
            decision_rule_version=None,
        )
    )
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

    c = TestClient(app)
    r = c.get("/api/scoring/decision-rule-versions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 4, body
    assert len(body["distinct_versions"]) == 2, body
    versions = {
        item["decision_rule_version"]: item for item in body["distinct_versions"]
    }
    assert versions["v1"]["rows"] == 2, body
    assert versions["v1"]["servers"] == 2, body
    assert versions["v1"]["model_versions"] == 1, body
    assert versions["v2"]["rows"] == 1, body
    assert versions["v2"]["servers"] == 1, body
    assert versions["v2"]["model_versions"] == 1, body
    assert body["null_version_rows"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)