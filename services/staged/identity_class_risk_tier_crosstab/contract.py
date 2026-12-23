"""contract.py -- acceptance self‑test for identity_class_risk_tier_crosstab.

Runs the service in an isolated FastAPI instance with an in‑memory SQLite
database, seeds minimal data, hits the endpoint and validates the payload.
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
    from app.models import Base, ServerIdentity, McpServerRegistry

    from .router import router

    # In‑memory SQLite engine
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Seed data
    sess = TestingSession()
    sess.add_all([
        # Server 1 – vendor, high risk
        ServerIdentity(
            server_id="srv1",
            base_key="bk1",
            canonical_server_id="c1",
            identity_class="vendor",
            identity_key="ik1",
            rule="r1",
        ),
        McpServerRegistry(
            server_id="srv1",
            name="Server 1",
            risk_tier="HIGH_RISK_ISOLATED",
        ),
        # Server 2 – vendor, trusted
        ServerIdentity(
            server_id="srv2",
            base_key="bk2",
            canonical_server_id="c2",
            identity_class="vendor",
            identity_key="ik2",
            rule="r2",
        ),
        McpServerRegistry(
            server_id="srv2",
            name="Server 2",
            risk_tier="TRUSTED_GENERAL",
        ),
        # Server 3 – individual, caution
        ServerIdentity(
            server_id="srv3",
            base_key="bk3",
            canonical_server_id="c3",
            identity_class="individual",
            identity_key="ik3",
            rule="r3",
        ),
        McpServerRegistry(
            server_id="srv3",
            name="Server 3",
            risk_tier="CAUTION_LIMITED",
        ),
    ])
    sess.commit()
    sess.close()

    # Dependency override yielding a fresh session per request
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
    resp = client.get("/api/identity/risk-tier-crosstab")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Basic shape checks
    assert body.get("total_servers") == 3, body
    classes = body.get("classes", [])
    assert len(classes) == 2, body

    vendor = next(c for c in classes if c.get("identity_class") == "vendor")
    assert vendor.get("total") == 2, vendor
    # high_risk_share should be 0.5 (1 high‑risk out of 2)
    assert round(vendor.get("high_risk_share", -1), 4) == 0.5, vendor

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)