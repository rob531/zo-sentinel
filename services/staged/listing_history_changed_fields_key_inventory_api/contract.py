"""contract.py -- acceptance self‑test for listing_history_changed_fields_key_inventory_api.

Runs the service with an in‑memory SQLite DB, seeds test data, issues a request
to the endpoint and validates the response.  Exits with 0 on success and prints
PASS, otherwise prints FAIL and exits non‑zero.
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
    from app.models import Base, McpListingHistory

    from .router import router

    # ------------------------------------------------------------------ #
    # In‑memory SQLite engine and session factory
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed test rows
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    sess.add(
        McpListingHistory(
            id=1,
            listing_sha256="hash1",
            server_id="srv1",
            changed_fields="name,description",
        )
    )
    sess.add(
        McpListingHistory(
            id=2,
            listing_sha256="hash2",
            server_id="srv1",
            changed_fields="description",
        )
    )
    sess.add(
        McpListingHistory(
            id=3,
            listing_sha256="hash3",
            server_id="srv1",
            changed_fields="url",
        )
    )
    sess.add(
        McpListingHistory(
            id=4,
            listing_sha256="hash4",
            server_id="srv1",
            changed_fields=None,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override that yields a fresh session per request
    # ------------------------------------------------------------------ #
    def _override():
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
    # Execute test request
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/listing-history/changed-fields-key-inventory")
    assert response.status_code == 200, response.text
    body = response.json()

    # ------------------------------------------------------------------ #
    # Validate response shape and content
    # ------------------------------------------------------------------ #
    assert body["total_rows"] == 4, body
    assert body["with_changes"] == 3, body

    # find the entry for the field "description"
    desc_entry = next(
        (item for item in body["field_counts"] if item.get("field") == "description"),
        None,
    )
    assert desc_entry is not None, f"missing description entry in {body['field_counts']}"
    assert desc_entry.get("count") == 2, f"expected count 2 for description, got {desc_entry}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)