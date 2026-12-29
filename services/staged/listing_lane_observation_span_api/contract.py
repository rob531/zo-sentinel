"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.listing_lane_observation_span_api.contract
"""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpListingHistory

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="srv-a",
                listing_sha256="sha-a-1",
                name="Listing A",
                registry_source="registry-a",
                url="https://example.test/a",
                description="First alpha observation",
                changed_fields="name",
                lane="alpha",
                observed_at=datetime(2025, 1, 1, 8, 0),
            ),
            McpListingHistory(
                id=2,
                server_id="srv-a",
                listing_sha256="sha-a-2",
                name="Listing A",
                registry_source="registry-a",
                url="https://example.test/a",
                description="Second alpha observation",
                changed_fields="description",
                lane="alpha",
                observed_at=datetime(2025, 1, 1, 16, 0),
            ),
            McpListingHistory(
                id=3,
                server_id="srv-b",
                listing_sha256="sha-b-1",
                name="Listing B",
                registry_source="registry-b",
                url="https://example.test/b",
                description="First beta observation",
                changed_fields="name",
                lane="beta",
                observed_at=datetime(2025, 1, 2, 9, 0),
            ),
            McpListingHistory(
                id=4,
                server_id="srv-b",
                listing_sha256="sha-b-2",
                name="Listing B",
                registry_source="registry-b",
                url="https://example.test/b",
                description="Second beta observation",
                changed_fields="url",
                lane="beta",
                observed_at=datetime(2025, 1, 2, 18, 0),
            ),
            McpListingHistory(
                id=5,
                server_id="srv-c",
                listing_sha256="sha-c-1",
                name="Listing C",
                registry_source="registry-c",
                url="https://example.test/c",
                description="Third beta observation",
                changed_fields="description",
                lane="beta",
                observed_at=datetime(2025, 1, 2, 20, 0),
            ),
        ]
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/listing/lane-observation-span")
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["total_rows"] == 5, body
    lanes = body["lanes"]
    assert len(lanes) == 2, body
    assert {entry["lane"] for entry in lanes} == {"alpha", "beta"}, body
    for entry in lanes:
        assert entry["first_observed_at"] <= entry["last_observed_at"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)