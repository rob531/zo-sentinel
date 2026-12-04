"""contract.py -- acceptance self‑test for the trust_score_band_histogram service.

Running this module as a script starts the service with an in‑memory SQLite
database, seeds it with test data, issues a request to the public endpoint and
asserts that the response matches the contract.  A zero exit code and the word
“PASS” indicate success.
"""
from __future__ import annotations

import sys
from typing import Generator

def run() -> bool:
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # In‑memory SQLite engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real data layer (must be used, not a stub)
    from app.db import get_session
    from app.models import Base, McpServerRegistry

    # Router that implements the endpoint under test
    from .router import router

    # ------------------------------------------------------------------ #
    # Set up an in‑memory SQLite database that mirrors the real schema.
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the database with five servers:
    #   * four have a trust_score (10, 35, 50, 90) and distinct verdicts
    #   * one has a NULL trust_score and its own verdict
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    sess.add(
        McpServerRegistry(
            server_id="srv1",
            name="Server 1",
            risk_tier="LOW",
            trust_score=10,
            verdict="V1",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv2",
            name="Server 2",
            risk_tier="MEDIUM",
            trust_score=35,
            verdict="V2",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv3",
            name="Server 3",
            risk_tier="MEDIUM",
            trust_score=50,
            verdict="V3",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv4",
            name="Server 4",
            risk_tier="HIGH",
            trust_score=90,
            verdict="V4",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv5",
            name="Server 5",
            risk_tier="LOW",
            trust_score=None,
            verdict="V5",
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override that yields a session bound to the in‑memory DB.
    # ------------------------------------------------------------------ #
    def _override() -> Generator:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build a minimal FastAPI app, mount the router and apply the override.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute the request and validate the contract.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/registry/trust-score-bands")
    assert response.status_code == 200, f"Unexpected status: {response.text}"
    body = response.json()

    # Expected top‑level keys
    assert body["total"] == 5, f"total mismatch: {body}"
    assert body["scored"] == 4, f"scored mismatch: {body}"
    assert body["unknown"] == 1, f"unknown mismatch: {body}"

    # Sum of band counts must equal total rows
    band_counts = sum(band["count"] for band in body["bands"])
    assert band_counts == 5, f"band counts sum {band_counts} != 5"

    # Verify the 80‑100 band contains exactly one server (the one with score 90)
    band_80_100 = next(
        (b for b in body["bands"] if b["min"] == 80 and b["max"] == 100), None
    )
    assert band_80_100 is not None, "80‑100 band missing"
    assert band_80_100["count"] == 1, f"80‑100 count {band_80_100['count']} != 1"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 – fail loudly
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)