"""contract.py -- the service's ACCEPTANCE self-test.

Runs `python -m services.staged.unauth_access_band_api.contract` and prints
PASS/FAIL. The test boots the service, mounts the router, overrides the DB
session with an in‑memory SQLite, seeds test data, and validates the API
behaviour.
"""
from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    """Execute the self‑test.

    Returns:
        True on success (the caller prints PASS), otherwise raises.
    """
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real application data layer
    from app.db import get_session
    from app.models import Base, McpUnauthAccess

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite DB and create the schema.
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed test rows: 4 rows, 3 distinct unauth_access bands, 2 sources.
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    sess.add_all(
        [
            McpUnauthAccess(
                server_id="srv1",
                source="src1",
                unauth_access="bandA",
                updated_at=datetime(2023, 1, 1, 12, 0, 0),
                url="http://a",
            ),
            McpUnauthAccess(
                server_id="srv2",
                source="src1",
                unauth_access="bandB",
                updated_at=datetime(2023, 1, 2, 12, 0, 0),
                url="http://b",
            ),
            McpUnauthAccess(
                server_id="srv3",
                source="src2",
                unauth_access="bandA",
                updated_at=datetime(2023, 1, 3, 12, 0, 0),
                url="http://c",
            ),
            McpUnauthAccess(
                server_id="srv4",
                source="src2",
                unauth_access="bandC",
                updated_at=datetime(2023, 1, 4, 12, 0, 0),
                url="http://d",
            ),
        ]
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override: each request gets a fresh TestingSession.
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app, mount router, apply override.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)

    # ------------------------------------------------------------------ #
    # 1️⃣ Unfiltered request – validate overall aggregation.
    # ------------------------------------------------------------------ #
    resp = client.get("/api/unauth/access-bands")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, dict), body
    bands = body.get("bands")
    assert isinstance(bands, list), body
    assert len(bands) == 3, f"expected 3 bands, got {len(bands)}"
    total_row_count = sum(b.get("row_count", 0) for b in bands)
    assert total_row_count == 4, f"expected 4 rows total, got {total_row_count}"

    # ------------------------------------------------------------------ #
    # 2️⃣ Source‑filtered request – ensure only rows from that source appear.
    # ------------------------------------------------------------------ #
    resp_src = client.get("/api/unauth/access-bands?source=src1")
    assert resp_src.status_code == 200, resp_src.text
    body_src = resp_src.json()
    bands_src = body_src.get("bands", [])
    total_row_count_src = sum(b.get("row_count", 0) for b in bands_src)
    assert total_row_count_src == 2, f"expected 2 rows for src1, got {total_row_count_src}"
    # The filtered response should contain exactly the bands that have rows
    # with source=src1 (bandA and bandB).
    band_labels_src = {b.get("band") for b in bands_src}
    assert band_labels_src == {"bandA", "bandB"}, f"unexpected bands for src1: {band_labels_src}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)