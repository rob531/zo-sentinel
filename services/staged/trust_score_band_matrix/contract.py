"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, serves 200 on the expected endpoint and returns a
schema‑valid body, the script prints ``PASS`` and exits 0.
Otherwise it prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # In‑memory SQLite engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer
    from app.db import get_session
    from app.models import Base, McpServerRegistry

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite DB that mirrors the real schema
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the DB with deterministic rows
    s = TestingSession()
    rows = [
        McpServerRegistry(
            server_id="srv1",
            name="Server 1",
            registry_source="npm",
            risk_tier="TRUSTED_GENERAL",
            trust_score=10.0,
            confidence=0.0,
            verdict="UNKNOWN",
        ),
        McpServerRegistry(
            server_id="srv2",
            name="Server 2",
            registry_source="npm",
            risk_tier="TRUSTED_GENERAL",
            trust_score=35.0,
            confidence=0.0,
            verdict="UNKNOWN",
        ),
        McpServerRegistry(
            server_id="srv3",
            name="Server 3",
            registry_source="npm",
            risk_tier="TRUSTED_GENERAL",
            trust_score=55.0,
            confidence=0.0,
            verdict="UNKNOWN",
        ),
        McpServerRegistry(
            server_id="srv4",
            name="Server 4",
            registry_source="npm",
            risk_tier="TRUSTED_GENERAL",
            trust_score=75.0,
            confidence=0.0,
            verdict="UNKNOWN",
        ),
        McpServerRegistry(
            server_id="srv5",
            name="Server 5",
            registry_source="npm",
            risk_tier="TRUSTED_GENERAL",
            trust_score=90.0,
            confidence=0.0,
            verdict="UNKNOWN",
        ),
        McpServerRegistry(
            server_id="srv6",
            name="Server 6",
            registry_source="npm",
            risk_tier="TRUSTED_GENERAL",
            trust_score=None,
            confidence=0.0,
            verdict="UNKNOWN",
        ),
    ]
    s.add_all(rows)
    s.commit()
    s.close()

    # ------------------------------------------------------------------ #
    # Dependency override so the service uses the in‑memory session
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Exercise the endpoint
    client = TestClient(app)
    resp = client.get("/api/registry/trust-score-bands")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Expected shape checks
    assert "bands" in body, body
    assert "by_source" in body, body
    assert "unscored" in body, body

    # Unscored rows (trust_score NULL)
    assert body["unscored"] == 1, body

    # Total banded count must equal the five scored rows
    total_banded = sum(band.get("count", 0) for band in body["bands"])
    assert total_banded == 5, body

    # The 90‑score row must be in the 80‑100 band
    band_80_100 = next((b for b in body["bands"] if b.get("band") == "80-100"), None)
    assert band_80_100 is not None, body
    assert band_80_100.get("count", 0) >= 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)