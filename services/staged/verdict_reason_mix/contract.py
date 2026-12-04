"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs a self‑test against an in‑memory SQLite DB that mirrors the real data
layer. The test starts a FastAPI app, mounts the service router, overrides the
DB session dependency, seeds a few ``McpServerRegistry`` rows and asserts that
the endpoint returns the expected JSON shape.
"""
from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    """Execute the self‑test.

    Returns ``True`` on success; any exception bubbles up to ``__main__`` which
    prints ``FAIL`` and exits with status 1.
    """
    # FastAPI & test client
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer (imported verbatim)
    from app.db import get_session
    from app.models import Base, McpServerRegistry

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # 1️⃣  Build an in‑memory SQLite engine and create the schema.
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # 2️⃣  Seed the database with deterministic rows.
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    now = datetime.utcnow()

    sess.add(
        McpServerRegistry(
            server_id="srv1",
            name="Server One",
            risk_tier="HIGH",
            verdict="TRUSTED_GENERAL",
            verdict_reasoning="Alpha reason",
            registry_source="src1",
            trust_score=0.8,
            last_assessed=now,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv2",
            name="Server Two",
            risk_tier="HIGH",
            verdict="TRUSTED_GENERAL",
            verdict_reasoning="Beta reason",
            registry_source="src1",
            trust_score=0.9,
            last_assessed=now,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv3",
            name="Server Three",
            risk_tier="MEDIUM",
            verdict="HIGH_RISK_ISOLATED",
            verdict_reasoning="Risky reason",
            registry_source="src2",
            trust_score=0.2,
            last_assessed=now,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv4",
            name="Server Four",
            risk_tier="LOW",
            verdict="OTHER",
            verdict_reasoning=None,  # NULL reasoning – should be omitted from top_reasons
            registry_source="src1",
            trust_score=0.5,
            last_assessed=now,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv5",
            name="Server Five",
            risk_tier="LOW",
            verdict="LOW_RISK",
            verdict_reasoning="Low reason",
            registry_source="src3",
            trust_score=0.6,
            last_assessed=now,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # 3️⃣  Dependency override that yields a fresh session per request.
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # 4️⃣  Build the FastAPI app, mount the router and apply the override.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # 5️⃣  Exercise the endpoint and assert the contract.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/verdict/reason-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    # total rows seeded
    assert body["total"] == 5, body

    # find the bucket for TRUSTED_GENERAL
    trusted_bucket = next(
        (b for b in body["buckets"] if b["key"] == "TRUSTED_GENERAL"), None
    )
    assert trusted_bucket is not None, body
    assert trusted_bucket["count"] == 2, trusted_bucket
    # avg_trust_score must be a float
    assert isinstance(trusted_bucket["avg_trust_score"], float), trusted_bucket

    # bucket with NULL reasoning should have empty top_reasons
    other_bucket = next((b for b in body["buckets"] if b["key"] == "OTHER"), None)
    assert other_bucket is not None, body
    assert other_bucket["top_reasons"] == [], other_bucket

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 – FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)