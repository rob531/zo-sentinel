"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.axis_score_rule_version_mix_api.contract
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
    s.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="srv1",
                axis_name="overall_risk",
                decision_rule_version="v1",
                model_version="model-a",
            ),
            McpLlmAxisScore(
                id=2,
                server_id="srv1",
                axis_name="auth_strength",
                decision_rule_version="v1",
                model_version="model-a",
            ),
            McpLlmAxisScore(
                id=3,
                server_id="srv2",
                axis_name="capability_breadth",
                decision_rule_version="v1",
                model_version="model-b",
            ),
            McpLlmAxisScore(
                id=4,
                server_id="srv2",
                axis_name="data_sensitivity",
                decision_rule_version="v2",
                model_version="model-b",
            ),
            McpLlmAxisScore(
                id=5,
                server_id="srv3",
                axis_name="network_egress",
                decision_rule_version="v2",
                model_version="model-a",
                escalated=True,
                escalated_to="maintainer_trust",
            ),
            McpLlmAxisScore(
                id=6,
                server_id="srv3",
                axis_name="maintainer_trust",
                decision_rule_version=None,
                model_version="model-b",
            ),
        ]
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
    r = c.get("/api/axis-scores/rule-version-mix")
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["total"] == 6, body
    assert len(body["rule_versions"]) == 2, body
    assert body["escalation"]["escalated_rows"] == 1, body
    assert body["missing_rule_version_rows"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)