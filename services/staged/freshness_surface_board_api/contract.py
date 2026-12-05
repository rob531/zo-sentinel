"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs `python -m services.staged.freshness_surface_board_api.contract` to verify that
the service boots, mounts, serves 200, and returns a schema‑valid body over the
REAL data layer (overridden to an in‑memory SQLite for hermeticity). Prints
PASS on success, otherwise FAIL and exits with status 1.
"""
from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # In‑memory SQLite setup
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer
    from app.db import get_session
    from app.models import Base, FreshnessStat

    # Router containing the endpoint under test
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite engine and create the required tables.
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the FreshnessStat table with three rows, one of which has a NULL
    # payload (to be rendered as an empty object by the endpoint).
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    now = datetime.utcnow()
    sess.add(
        FreshnessStat(
            surface="alpha",
            payload={"status": "ok"},
            computed_at=now,
            compute_seconds=1.2,
        )
    )
    sess.add(
        FreshnessStat(
            surface="beta",
            payload=None,  # NULL payload → {} in response
            computed_at=now,
            compute_seconds=2.5,
        )
    )
    sess.add(
        FreshnessStat(
            surface="gamma",
            payload={"detail": "finished"},
            computed_at=now,
            compute_seconds=0.8,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override so that the FastAPI app uses the in‑memory session.
    # ------------------------------------------------------------------ #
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
    # Execute the request against the test client and validate the contract.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/freshness/surfaces")
    assert response.status_code == 200, response.text
    body = response.json()

    # Basic shape checks
    assert "surfaces" in body, body
    assert "count" in body, body
    assert "generated_at" in body, body

    # Count must match seeded rows
    assert body["count"] == 3, body

    # Surfaces must be sorted alphabetically by `surface`
    surfaces = body["surfaces"]
    assert surfaces == sorted(surfaces, key=lambda x: x["surface"]), body

    # First surface alphabetically should be "alpha"
    assert surfaces[0]["surface"] == "alpha", body

    # Row with NULL payload must be rendered as an empty object
    beta_entry = next(s for s in surfaces if s["surface"] == "beta")
    assert beta_entry["payload"] == {}, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)