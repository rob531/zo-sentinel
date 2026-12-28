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

Run:  python -m services.staged.threat_intel_refs_aggregator_flag_mix_api.contract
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

    s = TestingSession()
    s.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            pulse_name="Example Pulse",
            is_aggregator=True,
            source="aggregator",
            source_url="https://example.test/1",
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.test",
            pulse_id="pulse-2",
            pulse_name="Example Pulse",
            is_aggregator=True,
            source="aggregator",
            source_url="https://example.test/2",
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="198.51.100.1",
            pulse_id="pulse-3",
            pulse_name="Example Pulse",
            is_aggregator=False,
            source="direct",
            source_url="https://example.test/3",
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="direct.example",
            pulse_id="pulse-4",
            pulse_name="Example Pulse",
            is_aggregator=False,
            source="direct",
            source_url="https://example.test/4",
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://direct.example/path",
            pulse_id="pulse-5",
            pulse_name="Example Pulse",
            is_aggregator=False,
            source="direct",
            source_url="https://example.test/5",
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
    assert body["total"] == 5, body
    assert len(body["groups"]) == 2, body

    groups = {group["is_aggregator"]: group for group in body["groups"]}
    assert groups[False]["count"] == 3, body
    assert groups[True]["count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)