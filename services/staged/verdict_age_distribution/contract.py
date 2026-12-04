"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script prints ``PASS`` and exits 0. Any exception causes ``FAIL`` and
a non‑zero exit code.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    """Boot the service with a temporary SQLite DB and exercise its endpoint."""
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy utilities for an in‑memory SQLite DB
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real application data layer (must be used, not a stub)
    from app.db import get_session
    from app.models import Base, McpServerRegistry

    # Router that implements the endpoint under test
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

    # Session factory bound to the in‑memory engine
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # 2️⃣  Seed the required test data.
    # ------------------------------------------------------------------ #
    now = datetime.utcnow()
    sess = TestingSession()
    # Server assessed today → bucket “0‑1d”
    sess.add(
        McpServerRegistry(
            server_id="srv_today",
            name="Today",
            risk_tier="HIGH",
            last_assessed=now,
            verdict="SAFE",
        )
    )
    # Server assessed 10 days ago → bucket “8‑30d”
    sess.add(
        McpServerRegistry(
            server_id="srv_10d",
            name="TenDays",
            risk_tier="MEDIUM",
            last_assessed=now - timedelta(days=10),
            verdict="SAFE",
        )
    )
    # Server assessed 40 days ago → bucket “31‑90d”
    sess.add(
        McpServerRegistry(
            server_id="srv_40d",
            name="FortyDays",
            risk_tier="LOW",
            last_assessed=now - timedelta(days=40),
            verdict="SAFE",
        )
    )
    # Server never assessed → bucket “never”
    sess.add(
        McpServerRegistry(
            server_id="srv_never",
            name="Never",
            risk_tier="HIGH",
            last_assessed=None,
            verdict=None,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # 3️⃣  Dependency override so the service uses the testing session.
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # 4️⃣  Build the FastAPI app, mount the router, and inject the override.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # 5️⃣  Exercise the endpoint via TestClient.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/verdict/age-buckets")
    assert response.status_code == 200, response.text
    body = response.json()

    # ------------------------------------------------------------------ #
    # 6️⃣  Validate the response shape and bucket contents.
    # ------------------------------------------------------------------ #
    # Expected buckets and their totals
    expected_totals = {
        "0-1d": 1,
        "2-7d": 0,
        "8-30d": 1,
        "31-90d": 1,
        "90d+": 0,
        "never": 1,
    }

    bucket_map = {b["bucket"]: b["total"] for b in body.get("buckets", [])}
    for bucket, exp_total in expected_totals.items():
        assert bucket_map.get(bucket, 0) == exp_total, f"Bucket {bucket} mismatch"

    # never_assessed should count the server with no verdict & no axis score
    assert body.get("never_assessed") == 1, "never_assessed count mismatch"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 – FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)