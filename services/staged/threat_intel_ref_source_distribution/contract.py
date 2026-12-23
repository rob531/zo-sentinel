"""contract.py -- the service's ACCEPTANCE self-test.

Runs the service in an isolated subprocess with an in‑memory SQLite database.
Seeds the required data, overrides the DB dependency, makes a request to the
endpoint and asserts the expected response.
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

    # In‑memory SQLite engine
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Seed data: 6 rows, 3 distinct sources, srcA has 2 aggregator rows
    sess = TestingSession()
    sess.add_all(
        [
            ThreatIntelRef(
                id=1,
                indicator_type="IP",
                indicator_value="1.1.1.1",
                pulse_id="p1",
                source="srcA",
                source_url="http://a",
                is_aggregator=True,
                fetched_at=datetime(2023, 1, 1, 0, 0, 0),
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="IP",
                indicator_value="2.2.2.2",
                pulse_id="p2",
                source="srcA",
                source_url="http://a",
                is_aggregator=True,
                fetched_at=datetime(2023, 1, 2, 0, 0, 0),
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="Domain",
                indicator_value="example.com",
                pulse_id="p3",
                source="srcB",
                source_url="http://b",
                is_aggregator=False,
                fetched_at=datetime(2023, 1, 3, 0, 0, 0),
            ),
            ThreatIntelRef(
                id=4,
                indicator_type="Domain",
                indicator_value="test.com",
                pulse_id="p4",
                source="srcB",
                source_url="http://b",
                is_aggregator=False,
                fetched_at=datetime(2023, 1, 4, 0, 0, 0),
            ),
            ThreatIntelRef(
                id=5,
                indicator_type="IP",
                indicator_value="3.3.3.3",
                pulse_id="p5",
                source="srcC",
                source_url="http://c",
                is_aggregator=False,
                fetched_at=datetime(2023, 1, 5, 0, 0, 0),
            ),
            ThreatIntelRef(
                id=6,
                indicator_type="IP",
                indicator_value="4.4.4.4",
                pulse_id="p6",
                source="srcC",
                source_url="http://c",
                is_aggregator=False,
                fetched_at=datetime(2023, 1, 6, 0, 0, 0),
            ),
        ]
    )
    sess.commit()
    sess.close()

    # Dependency override yielding a fresh session per request
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/threat-intel/source-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    # Expected assertions
    assert body["total"] == 6, body
    assert isinstance(body.get("by_source"), list), body
    assert len(body["by_source"]) == 3, body

    # Find the source with aggregator_count == 2
    src_a = next((s for s in body["by_source"] if s.get("source") == "srcA"), None)
    assert src_a is not None, body
    assert src_a.get("aggregator_count") == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)