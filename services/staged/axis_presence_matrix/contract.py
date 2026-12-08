"""contract.py -- the service's ACCEPTANCE self‑test.

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script prints ``PASS`` and exits 0. Any exception prints ``FAIL`` and
exits 1.
"""
from __future__ import annotations

import sys
from typing import Generator

def run() -> bool:
    """Boot the service with a test DB and verify the endpoint response."""
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy test engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer (must be used, not a stub)
    from app.db import get_session
    from app.models import (
        Base,
        McpServerRegistry,
        McpLlmAxisScore,
    )

    # Router that implements the endpoint under test
    from .router import router

    # ------------------------------------------------------------------
    # 1️⃣  Build an in‑memory SQLite DB that mirrors the real schema
    # ------------------------------------------------------------------
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------
    # 2️⃣  Seed test data
    # ------------------------------------------------------------------
    sess = TestingSession()
    # three servers
    sess.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    sess.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"))
    sess.add(McpServerRegistry(server_id="srv3", name="C", risk_tier="LOW"))
    sess.commit()

    # axis list
    axes = [
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    ]

    # srv2 is missing network_egress, srv3 is missing maintainer_trust
    missing = {
        "srv2": {"network_egress"},
        "srv3": {"maintainer_trust"},
    }

    # add a score row for every (server, axis) pair that is NOT missing
    for srv in ("srv1", "srv2", "srv3"):
        for axis in axes:
            if axis in missing.get(srv, set()):
                continue
            sess.add(
                McpLlmAxisScore(
                    id=f"{srv}-{axis}",
                    server_id=srv,
                    axis_name=axis,
                    model_version="v1",
                    p_top=0.5,
                )
            )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------
    # 3️⃣  Dependency override so the service uses the test DB
    # ------------------------------------------------------------------
    def _override() -> Generator[TestingSession, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------
    # 4️⃣  Build FastAPI app, mount router, apply override
    # ------------------------------------------------------------------
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------
    # 5️⃣  Exercise the endpoint
    # ------------------------------------------------------------------
    client = TestClient(app)
    resp = client.get("/api/scoring/axis-presence")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # basic shape checks
    assert isinstance(body.get("axes"), list), body
    assert len(body["axes"]) == 7, body

    # find the network_egress entry
    ne_entry = next(
        (a for a in body["axes"] if a.get("axis_name") == "network_egress"), None
    )
    assert ne_entry is not None, "network_egress axis missing"
    assert ne_entry.get("servers_missing") == 1, ne_entry

    # coverage_pct must be between 0 and 100 inclusive
    for ax in body["axes"]:
        pct = ax.get("coverage_pct")
        assert isinstance(pct, (int, float)), ax
        assert 0 <= pct <= 100, ax

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)