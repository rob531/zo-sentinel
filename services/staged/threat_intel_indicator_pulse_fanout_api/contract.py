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

Run:  python -m services.staged.threat_intel_indicator_pulse_fanout_api.contract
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
    from app.models import Base, ThreatIntelRef

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            ThreatIntelRef(
                id=1,
                indicator_type="ipv4",
                indicator_value="198.51.100.10",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                source="test",
                source_url="https://example.test/pulse-1",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="ipv4",
                indicator_value="198.51.100.10",
                pulse_id="pulse-2",
                pulse_name="Pulse Two",
                source="test",
                source_url="https://example.test/pulse-2",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="ipv4",
                indicator_value="203.0.113.20",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                source="test",
                source_url="https://example.test/pulse-1",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                id=4,
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-3",
                pulse_name="Pulse Three",
                source="test",
                source_url="https://example.test/pulse-3",
                is_aggregator=True,
            ),
        ]
    )
    session.commit()
    session.close()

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
    response = client.get("/api/intel/indicator-pulse-fanout")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["multi_pulse_count"] == 1, body
    assert body["total_refs"] == 4, body

    matching = [
        row
        for row in body["indicators"]
        if row["indicator_type"] == "ipv4"
        and row["indicator_value"] == "198.51.100.10"
    ]
    assert len(matching) == 1, body
    assert matching[0]["pulse_count"] == 2, body
    assert len(set(matching[0]["pulse_ids"])) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)