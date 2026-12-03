"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
seeds test data, invokes the endpoint and asserts the response shape and
values.

Exit code 0 prints ``PASS``; any exception prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Generator

def run() -> bool:
    # FastAPI / testing imports
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy in‑memory engine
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
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the test data
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    # server with scan_count = 0, never rescanned (last_scanned NULL)
    sess.add(
        McpServerRegistry(
            server_id="srv0",
            name="Zero",
            risk_tier="LOW",
            scan_count=0,
            last_scanned=None,
        )
    )
    # two servers with scan_count = 1
    sess.add(
        McpServerRegistry(
            server_id="srv1",
            name="OneA",
            risk_tier="MEDIUM",
            scan_count=1,
            last_scanned=datetime(2023, 1, 1, tzinfo=timezone.utc),
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv2",
            name="OneB",
            risk_tier="MEDIUM",
            scan_count=1,
            last_scanned=datetime(2023, 1, 2, tzinfo=timezone.utc),
        )
    )
    # one server with scan_count = 2
    sess.add(
        McpServerRegistry(
            server_id="srv3",
            name="Two",
            risk_tier="HIGH",
            scan_count=2,
            last_scanned=datetime(2023, 1, 3, tzinfo=timezone.utc),
        )
    )
    # one server with scan_count = 5
    sess.add(
        McpServerRegistry(
            server_id="srv4",
            name="Five",
            risk_tier="HIGH",
            scan_count=5,
            last_scanned=datetime(2023, 1, 4, tzinfo=timezone.utc),
        )
    )
    # one server with scan_count = 20
    sess.add(
        McpServerRegistry(
            server_id="srv5",
            name="Twenty",
            risk_tier="CRITICAL",
            scan_count=20,
            last_scanned=datetime(2023, 1, 5, tzinfo=timezone.utc),
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override that yields a fresh session per request
    # ------------------------------------------------------------------ #
    def _override() -> Generator:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app with router and overridden DB dependency
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute the request and assert the contract
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/registry/scan-depth-histogram")
    assert response.status_code == 200, response.text
    body = response.json()

    # total servers
    assert body["total"] == 6, body
    # never rescanned count
    assert body["never_rescanned"] == 1, body
    # bucket counts sum to total
    bucket_sum = sum(b["count"] for b in body["buckets"])
    assert bucket_sum == body["total"], f"bucket sum {bucket_sum} != total {body['total']}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)