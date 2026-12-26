"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs a self‑test that boots the service, mounts it with a FastAPI TestClient,
overrides the DB session with an in‑memory SQLite database, seeds a few rows
into ``McpServerRegistry`` and asserts that the ``/api/registry/source-tier-matrix``
endpoint returns the expected shape and values.

Exit code 0 prints ``PASS``; any exception prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry

from .router import router


def run() -> bool:
    # ------------------------------------------------------------------ #
    # In‑memory SQLite engine (SQLAlchemy) – mimics the real Postgres DB #
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # --------------------------------------------------- #
    # Seed deterministic data for the acceptance test   #
    # --------------------------------------------------- #
    sess = TestingSession()
    now = datetime.utcnow()
    # srcA – two servers, HIGH and LOW tiers
    sess.add(
        McpServerRegistry(
            server_id="srv1",
            name="Server 1",
            registry_source="srcA",
            risk_tier="HIGH",
            verdict="SAFE",
            trust_score=0.9,
            last_assessed=now,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv2",
            name="Server 2",
            registry_source="srcA",
            risk_tier="LOW",
            verdict="SAFE",
            trust_score=0.7,
            last_assessed=now,
        )
    )
    # srcB – two servers, HIGH and MEDIUM tiers
    sess.add(
        McpServerRegistry(
            server_id="srv3",
            name="Server 3",
            registry_source="srcB",
            risk_tier="HIGH",
            verdict="SAFE",
            trust_score=0.85,
            last_assessed=now,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv4",
            name="Server 4",
            registry_source="srcB",
            risk_tier="MEDIUM",
            verdict="SAFE",
            trust_score=0.6,
            last_assessed=now,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override – provide a fresh session per request          #
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app, include router, apply override                    #
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute request and validate response                               #
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    resp = client.get("/api/registry/source-tier-matrix")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # totals
    assert body["totals"]["servers"] == 4, body
    # sources list
    assert isinstance(body.get("sources"), list), body
    assert len(body["sources"]) == 2, body

    # verify a known count: srcA / HIGH == 1
    src_a = next(s for s in body["sources"] if s["registry_source"] == "srcA")
    high_tier = next(t for t in src_a["tiers"] if t["risk_tier"] == "HIGH")
    assert high_tier["count"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)