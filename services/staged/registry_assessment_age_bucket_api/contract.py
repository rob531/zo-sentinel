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

Run:  python -m services.staged.registry_assessment_age_bucket_api.contract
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
    from app.models import Base, McpServerRegistry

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
            McpServerRegistry(
                server_id="srv-0d",
                name="Zero days",
                risk_tier="HIGH",
                last_assessed=now,
            ),
            McpServerRegistry(
                server_id="srv-3d",
                name="Three days",
                risk_tier="HIGH",
                last_assessed=now - timedelta(days=3),
            ),
            McpServerRegistry(
                server_id="srv-20d",
                name="Twenty days",
                risk_tier="LOW",
                last_assessed=now - timedelta(days=20),
            ),
            McpServerRegistry(
                server_id="srv-200d",
                name="Two hundred days",
                risk_tier="LOW",
                last_assessed=now - timedelta(days=200),
            ),
            McpServerRegistry(
                server_id="srv-never",
                name="Never assessed",
                risk_tier="LOW",
                last_assessed=None,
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
    response = client.get("/api/registry/assessment-age")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 5, body
    buckets = {item["bucket"]: item for item in body["buckets"]}
    assert buckets["never_assessed"]["count"] == 1, body
    assert buckets["0-1d"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)