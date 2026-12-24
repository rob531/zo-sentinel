"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the test prints ``PASS`` and exits 0.
Otherwise it prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLite in‑memory engine for hermetic testing
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real data‑layer imports (must not be stubbed)
    from app.db import get_session
    from app.models import Base, ApiKey, Org

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite engine and create the tables we need.
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the DB:
    #   * two organisations (org_a, org_b)
    #   * three keys belonging to those orgs
    #   * one key whose org_id does not match any Org (orphan)
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    # organisations
    org_a = Org(id="org-a", name="Alpha")
    org_b = Org(id="org-b", name="Beta")
    sess.add_all([org_a, org_b])

    # keys
    now = datetime.now(timezone.utc)
    key1 = ApiKey(
        id="k1",
        org_id="org-a",
        key_hash="hash1",
        label="first",
        created_at=now,
    )
    key2 = ApiKey(
        id="k2",
        org_id="org-a",
        key_hash="hash2",
        label="second",
        created_at=now,
    )
    key3 = ApiKey(
        id="k3",
        org_id="org-b",
        key_hash="hash3",
        label="third",
        created_at=now,
    )
    # orphan key (org does not exist)
    key_orphan = ApiKey(
        id="k4",
        org_id="org-unknown",
        key_hash="hash4",
        label="orphan",
        created_at=now,
    )
    sess.add_all([key1, key2, key3, key_orphan])
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override so the service uses the in‑memory session.
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build the FastAPI app, mount the router, inject the override.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute the request and assert the contract.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/api-keys/per-org")
    assert response.status_code == 200, response.text
    body = response.json()

    # total number of keys (including orphan)
    assert body["total_keys"] == 4, body
    # number of distinct organisations present in the response
    assert body["org_count"] == 2, body
    # per‑org list length matches the two real orgs
    assert len(body["per_org"]) == 2, body
    # orphan list contains the unknown org with a single key
    orphan_ids = {o["org_id"] for o in body.get("orphans", [])}
    assert "org-unknown" in orphan_ids, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)