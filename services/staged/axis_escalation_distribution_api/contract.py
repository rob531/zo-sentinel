"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity).

Run:  python -m services.staged.axis_escalation_distribution_api.contract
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="srv-auth-1",
                axis_name="auth_strength",
                label="authentication",
                p_top=0.95,
                p_critical=0.90,
                escalated=True,
                escalated_to="security_review",
                scored_at=now,
                model_version="acceptance-model",
                decision_rule_version="acceptance-rule",
            ),
            McpLlmAxisScore(
                id=2,
                server_id="srv-auth-2",
                axis_name="auth_strength",
                label="authentication",
                p_top=0.80,
                p_critical=0.60,
                escalated=True,
                escalated_to="security_review",
                scored_at=now - timedelta(minutes=1),
                model_version="acceptance-model",
                decision_rule_version="acceptance-rule",
            ),
            McpLlmAxisScore(
                id=3,
                server_id="srv-network-1",
                axis_name="network_egress",
                label="network_egress",
                p_top=0.75,
                p_critical=0.70,
                escalated=True,
                escalated_to="network_policy",
                scored_at=now - timedelta(minutes=2),
                model_version="acceptance-model",
                decision_rule_version="acceptance-rule",
            ),
            McpLlmAxisScore(
                id=4,
                server_id="srv-normal-1",
                axis_name="auth_strength",
                label="authentication",
                p_top=0.20,
                p_critical=0.10,
                escalated=False,
                escalated_to=None,
                scored_at=now - timedelta(minutes=3),
                model_version="acceptance-model",
                decision_rule_version="acceptance-rule",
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
    response = client.get("/api/axes/escalation-distribution?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert body["total_escalated"] == 3, body

    by_axis = {entry["axis_name"]: entry for entry in body["by_axis"]}
    assert "auth_strength" in by_axis, body
    assert "network_egress" in by_axis, body
    assert by_axis["auth_strength"]["escalated_count"] == 2, body
    assert by_axis["network_egress"]["escalated_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)