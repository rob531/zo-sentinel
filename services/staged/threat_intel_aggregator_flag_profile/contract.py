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

Run:  python -m services.staged.threat_intel_aggregator_flag_profile.contract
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    fetched_at = datetime.utcnow()
    s = TestingSession()
    s.add(
        ThreatIntelRef(
            indicator_type="ipv4",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            pulse_name="Aggregator pulse 1",
            pulse_created=fetched_at,
            is_aggregator=True,
            source="feed-a",
            source_url="https://feed-a.example/1",
            fetched_at=fetched_at,
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.test",
            pulse_id="pulse-2",
            pulse_name="Aggregator pulse 2",
            pulse_created=fetched_at,
            is_aggregator=True,
            source="feed-b",
            source_url="https://feed-b.example/2",
            fetched_at=fetched_at,
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="ipv4",
            indicator_value="198.51.100.2",
            pulse_id="pulse-3",
            pulse_name="Single-source pulse 1",
            pulse_created=fetched_at,
            is_aggregator=False,
            source="feed-c",
            source_url="https://feed-c.example/3",
            fetched_at=fetched_at,
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://single-source.example/item",
            pulse_id="pulse-4",
            pulse_name="Single-source pulse 2",
            pulse_created=fetched_at,
            is_aggregator=False,
            source="feed-d",
            source_url="https://feed-d.example/4",
            fetched_at=fetched_at,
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
    r = c.get("/api/threat-intel/aggregator-profile")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_indicators"] == 4, body
    assert body["aggregator_row_count"] == 2, body
    assert len(body["by_indicator_type"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)