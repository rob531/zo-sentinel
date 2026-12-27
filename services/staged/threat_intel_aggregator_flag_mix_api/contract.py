"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, ThreatIntelRef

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
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="198.51.100.10",
            is_aggregator=True,
            pulse_id="pulse-1",
            source="alpha",
            source_url="https://example.test/1",
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.test",
            is_aggregator=True,
            pulse_id="pulse-2",
            source="beta",
            source_url="https://example.test/2",
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="203.0.113.20",
            is_aggregator=False,
            pulse_id="pulse-3",
            source="alpha",
            source_url="https://example.test/3",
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
    r = c.get("/api/threat-intel/aggregator-flag-mix")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["groups"]) == 2, body

    aggregator_groups = [
        group for group in body["groups"] if group["is_aggregator"] is True
    ]
    assert len(aggregator_groups) == 1, body
    assert aggregator_groups[0]["indicators"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)