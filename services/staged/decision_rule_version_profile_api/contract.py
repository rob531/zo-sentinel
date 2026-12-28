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

Run:  python -m services.staged.decision_rule_version_profile_api.contract
    ->  prints PASS / FAIL, exits 0/1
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

    t0 = datetime(2024, 1, 1, 12, 0, 0)
    t1 = t0 + timedelta(hours=1)
    t2 = t0 + timedelta(hours=2)
    t3 = t0 + timedelta(hours=3)

    s = TestingSession()
    s.add(
        McpLlmAxisScore(
            id="axis-1",
            server_id="srv1",
            axis_name="accuracy",
            model_version="model-a",
            decision_rule_version="v1",
            scored_at=t0,
        )
    )
    s.add(
        McpLlmAxisScore(
            id="axis-2",
            server_id="srv2",
            axis_name="accuracy",
            model_version="model-b",
            decision_rule_version="v1",
            scored_at=t1,
        )
    )
    s.add(
        McpLlmAxisScore(
            id="axis-3",
            server_id="srv1",
            axis_name="safety",
            model_version="model-a",
            decision_rule_version="v2",
            scored_at=t2,
        )
    )
    s.add(
        McpLlmAxisScore(
            id="axis-4",
            server_id="srv3",
            axis_name="safety",
            model_version="model-a",
            decision_rule_version=None,
            scored_at=t3,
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
    r = c.get("/api/profiles/decision-rule-version")
    assert r.status_code == 200, r.text
    body = r.json()

    assert "generated_at" in body, body
    versions = body["versions"]
    assert isinstance(versions, list), body
    assert len(versions) == 3, versions

    by_key = {}
    for entry in versions:
        key = entry["decision_rule_version"]
        assert key not in by_key, versions
        by_key[key] = entry

    assert set(by_key) == {"v1", "v2", "unknown"}, by_key

    v1 = by_key["v1"]
    assert v1["servers"] == 2, v1
    assert v1["rows"] == 2, v1
    assert sorted(v1["model_versions"]) == ["model-a", "model-b"], v1
    assert v1["first_scored_at"] is not None, v1
    assert v1["last_scored_at"] is not None, v1

    v2 = by_key["v2"]
    assert v2["servers"] == 1, v2
    assert v2["rows"] == 1, v2
    assert v2["model_versions"] == ["model-a"], v2

    unknown = by_key["unknown"]
    assert unknown["servers"] == 1, unknown
    assert unknown["rows"] == 1, unknown
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)