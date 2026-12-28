"""contract.py -- the service's ACCEPTANCE self‑test.

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script prints ``PASS`` and exits 0.
Otherwise it prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    """Boot the service with a test DB, seed data, hit the endpoint and verify."""
    # FastAPI / testing imports
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer
    from app.db import get_session
    from app.models import Base, McpListingHistory

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # 1️⃣  Build an in‑memory SQLite engine that mimics the real DB schema
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # --------------------------------------------------------------- #
    # 2️⃣  Seed the test data (3 rows, 2 lanes, 2 changed_fields values)
    # --------------------------------------------------------------- #
    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                server_id="srv1",
                listing_sha256="hash1",
                name="listing‑1",
                registry_source="src1",
                url="https://example.com/1",
                description="desc‑1",
                changed_fields="fieldA",
                lane="lane1",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv2",
                listing_sha256="hash2",
                name="listing‑2",
                registry_source="src1",
                url="https://example.com/2",
                description="desc‑2",
                changed_fields="fieldA",
                lane="lane1",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv3",
                listing_sha256="hash3",
                name="listing‑3",
                registry_source="src2",
                url="https://example.com/3",
                description="desc‑3",
                changed_fields="fieldB",
                lane="lane2",
                observed_at=now,
            ),
        ]
    )
    session.commit()
    session.close()

    # --------------------------------------------------------------- #
    # 3️⃣  Dependency override – provide the test session to the service
    # --------------------------------------------------------------- #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # --------------------------------------------------------------- #
    # 4️⃣  Assemble FastAPI app with the router and the override
    # --------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # --------------------------------------------------------------- #
    # 5️⃣  Exercise the endpoint
    # --------------------------------------------------------------- #
    client = TestClient(app)
    resp = client.get("/api/registry/listing-history/changed-fields?days=1")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # --------------------------------------------------------------- #
    # 6️⃣  Verify response shape and content
    # --------------------------------------------------------------- #
    assert body.get("days") == 1, body
    groups = body.get("groups")
    assert isinstance(groups, list) and len(groups) == 2, body

    # Helper to locate a group
    def find_group(registry_source, lane, changed_field):
        for g in groups:
            if (
                g.get("registry_source") == registry_source
                and g.get("lane") == lane
                and g.get("changed_field") == changed_field
            ):
                return g
        return None

    g1 = find_group("src1", "lane1", "fieldA")
    assert g1 is not None, f"missing group src1/lane1/fieldA: {body}"
    assert g1.get("count") == 2, g1
    assert g1.get("distinct_servers") == 2, g1

    g2 = find_group("src2", "lane2", "fieldB")
    assert g2 is not None, f"missing group src2/lane2/fieldB: {body}"
    assert g2.get("count") == 1, g2
    assert g2.get("distinct_servers") == 1, g2

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 – FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)