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

Run:  python -m services.staged.listing_history_changed_fields_profile_api.contract
-> prints PASS / FAIL, exits 0/1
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpListingHistory(
            listing_sha256="sha-1",
            server_id="srv1",
            changed_fields="name,url",
        )
    )
    s.add(
        McpListingHistory(
            listing_sha256="sha-2",
            server_id="srv2",
            changed_fields="description",
        )
    )
    s.add(
        McpListingHistory(
            listing_sha256="sha-3",
            server_id="srv3",
            changed_fields="name",
        )
    )
    s.add(
        McpListingHistory(
            listing_sha256="sha-4",
            server_id="srv4",
            changed_fields=None,
        )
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
    r = c.get("/api/profile/listing-history-changed-fields")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 4, body
    assert body["null_or_empty_rows"] == 1, body

    by_field = {item["field"]: item for item in body["by_field"]}
    assert by_field["name"]["count"] == 2, body
    assert by_field["name"]["distinct_servers"] == 2, body
    assert by_field["url"]["count"] == 1, body
    assert by_field["description"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)