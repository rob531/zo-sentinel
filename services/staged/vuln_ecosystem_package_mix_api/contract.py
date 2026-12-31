"""contract.py -- the service's ACCEPTANCE self‑test.

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts the router, serves 200 and returns a
schema‑valid body, the script prints ``PASS`` and exits 0.
Otherwise it prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys
from typing import Generator

def run() -> bool:
    # FastAPI / testing imports
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLite in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Application data layer
    from app.db import get_session
    from app.models import Base, VulnAdvisory

    # Router that implements the endpoint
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
    # Seed minimal data required for the acceptance test
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    sess.add(
        VulnAdvisory(
            id="adv1",
            feed="feed1",
            source_url="http://example.com/1",
            ecosystem="npm",
            package="lodash",
            content_hash="hash1",
        )
    )
    sess.add(
        VulnAdvisory(
            id="adv2",
            feed="feed1",
            source_url="http://example.com/2",
            ecosystem="npm",
            package="lodash",
            content_hash="hash2",
        )
    )
    sess.add(
        VulnAdvisory(
            id="adv3",
            feed="feed2",
            source_url="http://example.com/3",
            ecosystem="pypi",
            package="requests",
            content_hash="hash3",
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
    # Assemble the FastAPI app with the router and the overridden session
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute the request against the test client
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/vuln/ecosystem-package-mix")
    assert response.status_code == 200, response.text
    body = response.json()

    # ------------------------------------------------------------------ #
    # Validate the shape and content of the response
    # ------------------------------------------------------------------ #
    assert body["total"] == 3, body
    ecosystems = body.get("ecosystems", [])
    assert len(ecosystems) == 2, body

    # Build a lookup for easier assertions
    eco_lookup = {e["ecosystem"]: e for e in ecosystems}
    assert eco_lookup["npm"]["advisory_count"] == 2, body
    assert eco_lookup["npm"]["distinct_packages"] == 1, body
    assert eco_lookup["pypi"]["advisory_count"] == 1, body
    assert eco_lookup["pypi"]["distinct_packages"] == 1, body

    # Top packages list should contain at least the two packages we inserted
    top_packages = body.get("top_packages", [])
    assert any(p["ecosystem"] == "npm" and p["package"] == "lodash" for p in top_packages), body
    assert any(p["ecosystem"] == "pypi" and p["package"] == "requests" for p in top_packages), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)