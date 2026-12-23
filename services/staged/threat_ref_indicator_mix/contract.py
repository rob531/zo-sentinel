"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite database.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script prints ``PASS`` and exits with status 0. Any exception causes a
``FAIL`` print and a non‑zero exit code.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

def run() -> bool:
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy core for an in‑memory SQLite engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real application data layer (must be used, not a stub)
    from app.db import get_session
    from app.models import Base, ThreatIntelRef

    # Router that implements the endpoint under test
    from .router import router

    # ------------------------------------------------------------------
    # Build an in‑memory SQLite engine that mimics the real DB schema.
    # ------------------------------------------------------------------
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------
    # Seed the database with deterministic rows.
    # ------------------------------------------------------------------
    now = datetime.now(timezone.utc)
    sess = TestingSession()
    sess.add(
        ThreatIntelRef(
            id=1,
            indicator_type="ipv4",
            indicator_value="1.1.1.1",
            pulse_id="p1",
            source="otx",
            source_url="http://example.com/otx1",
            fetched_at=now,
            is_aggregator=False,
        )
    )
    sess.add(
        ThreatIntelRef(
            id=2,
            indicator_type="ipv4",
            indicator_value="2.2.2.2",
            pulse_id="p2",
            source="otx",
            source_url="http://example.com/otx2",
            fetched_at=now,
            is_aggregator=False,
        )
    )
    sess.add(
        ThreatIntelRef(
            id=3,
            indicator_type="domain",
            indicator_value="example.com",
            pulse_id="p3",
            source="abusech",
            source_url="http://example.com/abuse1",
            fetched_at=now,
            is_aggregator=False,
        )
    )
    sess.add(
        ThreatIntelRef(
            id=4,
            indicator_type="sha256",
            indicator_value="abcdabcdabcdabcdabcdabcdabcdabcdabcdabcdabcdabcdabcdabcdabcdabcd",
            pulse_id="p4",
            source="abusech",
            source_url="http://example.com/abuse2",
            fetched_at=now,
            is_aggregator=True,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------
    # Dependency override so the service uses the in‑memory session.
    # ------------------------------------------------------------------
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------
    # Assemble FastAPI app with the router and overridden dependency.
    # ------------------------------------------------------------------
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------
    # Execute the request and validate the response.
    # ------------------------------------------------------------------
    client = TestClient(app)
    response = client.get("/api/threat/indicator-mix")
    assert response.status_code == 200, response.text
    body = response.json()

    # Expected shape checks
    assert body["total"] == 4, body
    assert isinstance(body.get("by_indicator_type"), list), body
    assert len(body["by_indicator_type"]) == 3, body
    # Find the ipv4 entry
    ipv4_entry = next(
        (e for e in body["by_indicator_type"] if e["indicator_type"] == "ipv4"), None
    )
    assert ipv4_entry is not None, body
    assert ipv4_entry["count"] == 2, body

    # out-of-range windows are refused, not a 500 from an overflowing date
    for days in (0, 10**9):
        assert client.get("/api/threat/indicator-mix", params={"days": days}).status_code == 422

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)
