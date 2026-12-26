"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts the router, serves 200 and returns a
schema‑valid body, the script prints ``PASS`` and exits 0.
Otherwise it prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys
from typing import Generator

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLite in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real data layer imports
    from app.db import get_session
    from app.models import Base, ServerIdentity

    # Router for this service
    from .router import router

    # ------------------------------------------------------------------
    # Build an in‑memory SQLite DB that mirrors the real schema
    # ------------------------------------------------------------------
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Seed three rows:
    #   srv1 – canonical (server_id == canonical_server_id)
    #   srv2 – collapsed onto srv1
    #   srv3 – collapsed onto srv1
    sess = TestingSession()
    sess.add(
        ServerIdentity(
            server_id="srv1",
            canonical_server_id="srv1",
            base_key="bk1",
            identity_class="classA",
            identity_key="ik1",
            rule="r1",
        )
    )
    sess.add(
        ServerIdentity(
            server_id="srv2",
            canonical_server_id="srv1",
            base_key="bk2",
            identity_class="classA",
            identity_key="ik2",
            rule="r1",
        )
    )
    sess.add(
        ServerIdentity(
            server_id="srv3",
            canonical_server_id="srv1",
            base_key="bk3",
            identity_class="classA",
            identity_key="ik3",
            rule="r1",
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------
    # Dependency override: provide a fresh session per request
    # ------------------------------------------------------------------
    def _override() -> Generator[TestingSession, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------
    # Build FastAPI app with the router and the overridden dependency
    # ------------------------------------------------------------------
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------
    # Execute the request against the test client
    # ------------------------------------------------------------------
    client = TestClient(app)
    response = client.get("/api/identity/canonical-drift")
    assert response.status_code == 200, response.text
    body = response.json()

    # Expected shape checks
    assert body["total_rows"] == 3, body
    # identity_classes list must contain our class entry
    ic_entry = next(
        (ic for ic in body["identity_classes"] if ic["identity_class"] == "classA"),
        None,
    )
    assert ic_entry is not None, body
    assert ic_entry["canonical_count"] == 1, body
    assert ic_entry["collapsed_count"] == 2, body
    # Largest family size (collapsed members) should be 2
    assert body["largest_family_size"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)