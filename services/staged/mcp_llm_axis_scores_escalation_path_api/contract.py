"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

Run:  python -m services._exemplar.contract   ->  prints PASS / FAIL, exits 0/1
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
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv3", name="C", risk_tier="LOW"))
    session.add(
        McpLlmAxisScore(
            id=1,
            server_id="srv1",
            axis_name="security",
            label="security",
            model_version="test-model",
            p_top=0.95,
            p_critical=0.05,
            p_danger=0.01,
            escalated=True,
            escalated_to="HIGH_RISK_ISOLATED",
        )
    )
    session.add(
        McpLlmAxisScore(
            id=2,
            server_id="srv2",
            axis_name="security",
            label="security",
            model_version="test-model",
            p_top=0.80,
            p_critical=0.01,
            p_danger=0.01,
            escalated=False,
            escalated_to=None,
        )
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/scores/escalation-paths")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_escalated"] == 1, body
    paths = body["paths"]
    assert any(
        path["axis_name"] == "security"
        and path["escalated"] is True
        and path["escalated_to"] == "HIGH_RISK_ISOLATED"
        and path["count"] == 1
        for path in paths
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)