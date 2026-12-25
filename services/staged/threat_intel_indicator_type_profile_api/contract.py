"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
seeds test data, calls the endpoint and validates the response.
"""

from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, ThreatIntelRef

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
    # Seed test data
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    now = datetime.utcnow()
    later = datetime.utcnow()

    sess.add(
        ThreatIntelRef(
            id=1,
            indicator_type="typeA",
            indicator_value="val1",
            pulse_id="p1",
            source="src1",
            source_url="http://src1",
            is_aggregator=False,
            fetched_at=now,
        )
    )
    sess.add(
        ThreatIntelRef(
            id=2,
            indicator_type="typeA",
            indicator_value="val2",
            pulse_id="p2",
            source="src2",
            source_url="http://src2",
            is_aggregator=True,
            fetched_at=later,
        )
    )
    sess.add(
        ThreatIntelRef(
            id=3,
            indicator_type="typeB",
            indicator_value="val3",
            pulse_id="p3",
            source="src1",
            source_url="http://src1",
            is_aggregator=False,
            fetched_at=now,
        )
    )
    sess.add(
        ThreatIntelRef(
            id=4,
            indicator_type="typeC",
            indicator_value="val4",
            pulse_id="p4",
            source="src3",
            source_url="http://src3",
            is_aggregator=False,
            fetched_at=now,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override to use the in‑memory session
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
    # Execute test request
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/threat-intel/indicator-types")
    assert response.status_code == 200, response.text
    body = response.json()
    indicator_types = body.get("indicator_types")
    assert isinstance(indicator_types, list), body
    assert len(indicator_types) == 3, body

    # Find the entry for "typeA"
    type_a = next((it for it in indicator_types if it.get("indicator_type") == "typeA"), None)
    assert type_a is not None, body
    assert type_a.get("count") == 2, type_a
    assert type_a.get("aggregator_count") == 1, type_a
    # sources count should be 2 (src1 and src2)
    assert type_a.get("sources") == 2, type_a

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)