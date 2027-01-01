"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.threat_intel_source_diversity_api.contract` -- and a
zero exit is the proof that the service boots, mounts, serves 200, and returns
a schema-valid body over the REAL data layer (overridden to an in-memory SQLite
for hermeticity). A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip.

Run:  python -m services.staged.threat_intel_source_diversity_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import ThreatIntelRef

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            pulse_name="Pulse One",
            pulse_created=now - timedelta(days=2),
            is_aggregator=False,
            source="alpha",
            source_url="https://alpha.example/1",
            fetched_at=now - timedelta(seconds=10),
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.org",
            pulse_id="pulse-2",
            pulse_name="Pulse Two",
            pulse_created=now - timedelta(days=1),
            is_aggregator=True,
            source="alpha",
            source_url="https://alpha.example/2",
            fetched_at=now - timedelta(seconds=30),
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="198.51.100.2",
            pulse_id="pulse-3",
            pulse_name="Pulse Three",
            pulse_created=now - timedelta(hours=12),
            is_aggregator=False,
            source="beta",
            source_url="https://beta.example/3",
            fetched_at=now - timedelta(seconds=20),
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.net",
            pulse_id="pulse-4",
            pulse_name="Pulse Four",
            pulse_created=now - timedelta(hours=6),
            is_aggregator=False,
            source="beta",
            source_url="https://beta.example/4",
            fetched_at=now - timedelta(seconds=40),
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
    r = c.get("/api/threat-intel/source-diversity")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_refs"] == 4, body
    assert body["distinct_sources"] == 2, body
    assert len(body["by_indicator_type"]) == 2, body
    assert sum(item["count"] for item in body["by_aggregator_flag"]) == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)