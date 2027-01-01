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

Run:  python -m services.staged.mcp_registry_confidence_band_api.contract
      -> prints PASS / FAIL, exits 0/1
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
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-very-low-1",
                name="Very Low 1",
                confidence=0.0,
                verdict="ALLOW",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-very-low-2",
                name="Very Low 2",
                confidence=0.1,
                verdict="BLOCK",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-low-1",
                name="Low 1",
                confidence=0.2,
                verdict="ALLOW",
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-low-2",
                name="Low 2",
                confidence=0.3,
                verdict="BLOCK",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-medium-1",
                name="Medium 1",
                confidence=0.4,
                verdict="ALLOW",
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-medium-2",
                name="Medium 2",
                confidence=0.5,
                verdict="BLOCK",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-high-1",
                name="High 1",
                confidence=0.6,
                verdict="ALLOW",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-very-high-1",
                name="Very High 1",
                confidence=0.8,
                verdict="ALLOW",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-unknown-1",
                name="Unknown 1",
                confidence=None,
                verdict="UNKNOWN",
                risk_tier="MEDIUM",
            ),
        ]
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
    response = client.get("/api/registry/confidence-bands")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["bands"]) == 5, body
    assert body["unknown"]["count"] == 1, body
    assert sum(item["count"] for item in body["bands"]) == body["total"] - body["unknown"]["count"], body
    assert {item["band"] for item in body["bands"]} == {
        "very_low",
        "low",
        "medium",
        "high",
        "very_high",
    }, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)