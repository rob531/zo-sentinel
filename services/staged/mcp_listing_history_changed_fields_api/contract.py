"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs `python -m services.staged.mcp_listing_history_changed_fields_api.contract`
which starts the FastAPI router with an in‑memory SQLite DB, seeds known data,
hits the endpoint and validates the response.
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
    # Seed deterministic rows
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    rows = [
        McpListingHistory(
            server_id="srv1",
            listing_sha256="sha1",
            name="listing1",
            lane="lane1",
            registry_source="srcA",
            changed_fields="field1,field2",
        ),
        McpListingHistory(
            server_id="srv1",
            listing_sha256="sha2",
            name="listing2",
            lane="lane1",
            registry_source="srcA",
            changed_fields="field1",
        ),
        McpListingHistory(
            server_id="srv2",
            listing_sha256="sha3",
            name="listing3",
            lane="lane1",
            registry_source="srcA",
            changed_fields="",  # no‑change observation
        ),
        McpListingHistory(
            server_id="srv3",
            listing_sha256="sha4",
            name="listing4",
            lane="lane2",
            registry_source="srcB",
            changed_fields="field2",
        ),
        McpListingHistory(
            server_id="srv4",
            listing_sha256="sha5",
            name="listing5",
            lane="lane2",
            registry_source="srcB",
            changed_fields="",  # no‑change observation
        ),
    ]
    sess.add_all(rows)
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override to use the testing session
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app with router and overrides
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute request and validate response
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    resp = client.get("/api/mcp/listing-history/changed-fields")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    lanes = body.get("lanes")
    assert isinstance(lanes, list) and len(lanes) == 2, body

    # Helper to locate a lane entry
    def find(lane: str, src: str):
        for entry in lanes:
            if entry.get("lane") == lane and entry.get("registry_source") == src:
                return entry
        raise AssertionError(f"Missing entry for lane={lane}, src={src}")

    # lane1 / srcA expectations
    e1 = find("lane1", "srcA")
    assert e1["total_observations"] == 3, e1
    assert e1["no_change_count"] == 1, e1
    assert e1["distinct_servers"] == 2, e1
    assert e1["field_counts"] == {"field1": 2, "field2": 1}, e1

    # lane2 / srcB expectations
    e2 = find("lane2", "srcB")
    assert e2["total_observations"] == 2, e2
    assert e2["no_change_count"] == 1, e2
    assert e2["distinct_servers"] == 2, e2
    assert e2["field_counts"] == {"field2": 1}, e2

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)