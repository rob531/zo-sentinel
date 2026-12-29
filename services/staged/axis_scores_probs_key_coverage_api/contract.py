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

Run:  python -m services.staged.axis_scores_probs_key_coverage_api.contract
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
    from app.models import Base, McpLlmAxisScore, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    s.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="LOW"))
    s.add(
        McpLlmAxisScore(
            id=1,
            server_id="srv1",
            axis_name="axis_a",
            label="positive",
            label_index=0,
            probs={"a": 0.75, "b": 0.25},
            p_top=0.75,
            p_critical=0.75,
            p_danger=0.25,
            escalated=False,
            decision_rule_version="v1",
            model_version="model-v1",
            adapter_sha256="sha256-a",
        )
    )
    s.add(
        McpLlmAxisScore(
            id=2,
            server_id="srv1",
            axis_name="axis_b",
            label="negative",
            label_index=1,
            probs={},
            p_top=None,
            p_critical=None,
            p_danger=None,
            escalated=False,
            decision_rule_version="v1",
            model_version="model-v1",
            adapter_sha256="sha256-b",
        )
    )
    s.add(
        McpLlmAxisScore(
            id=3,
            server_id="srv2",
            axis_name="axis_c",
            label="unknown",
            label_index=None,
            probs=None,
            p_top=None,
            p_critical=None,
            p_danger=None,
            escalated=False,
            decision_rule_version="v1",
            model_version="model-v1",
            adapter_sha256="sha256-c",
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
    r = c.get("/api/axis/scores/probs-key-coverage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["axes"]) == 3, body
    assert body["total_rows"] == 3, body

    axes = {axis["axis_name"]: axis for axis in body["axes"]}
    assert axes["axis_a"]["rows"] == 1, body
    assert axes["axis_a"]["rows_with_probs"] == 1, body
    assert axes["axis_a"]["rows_empty"] == 0, body
    assert {key["key"]: key["count"] for key in axes["axis_a"]["keys"]} == {
        "a": 1,
        "b": 1,
    }, body

    assert axes["axis_b"]["rows_empty"] == 1, body
    assert axes["axis_b"]["rows_with_probs"] == 0, body
    assert axes["axis_c"]["rows_empty"] == 1, body
    assert axes["axis_c"]["rows_with_probs"] == 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)