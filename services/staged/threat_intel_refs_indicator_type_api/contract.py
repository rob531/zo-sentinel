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

Run:  python -m services.staged.threat_intel_refs_indicator_type_api.contract
->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta, timezone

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
    s.add_all(
        [
            ThreatIntelRef(
                id=1,
                indicator_type="ip",
                indicator_value="192.0.2.10",
                pulse_id="pulse-ip-1",
                pulse_name="IP pulse",
                pulse_created=now - timedelta(days=3),
                is_aggregator=False,
                source="alpha",
                source_url="https://alpha.example/ip/192.0.2.10",
                fetched_at=now - timedelta(days=3),
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="ip",
                indicator_value="192.0.2.10",
                pulse_id="pulse-ip-2",
                pulse_name="IP pulse 2",
                pulse_created=now - timedelta(days=2),
                is_aggregator=False,
                source="beta",
                source_url="https://beta.example/ip/192.0.2.10",
                fetched_at=now - timedelta(days=2),
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="ip",
                indicator_value="198.51.100.20",
                pulse_id="pulse-ip-3",
                pulse_name="IP pulse 3",
                pulse_created=now - timedelta(days=1),
                is_aggregator=True,
                source="alpha",
                source_url="https://alpha.example/ip/198.51.100.20",
                fetched_at=now - timedelta(days=1),
            ),
            ThreatIntelRef(
                id=4,
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-domain-1",
                pulse_name="Domain pulse",
                pulse_created=now - timedelta(days=4),
                is_aggregator=False,
                source="alpha",
                source_url="https://alpha.example/domain/example.test",
                fetched_at=now - timedelta(days=4),
            ),
            ThreatIntelRef(
                id=5,
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-domain-2",
                pulse_name="Domain pulse 2",
                pulse_created=now - timedelta(hours=12),
                is_aggregator=False,
                source="beta",
                source_url="https://beta.example/domain/example.org",
                fetched_at=now - timedelta(hours=12),
            ),
        ]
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

    client = TestClient(app)
    response = client.get("/api/threat-intel/indicator-types")
    assert response.status_code == 200, response.text
    body = response.json()

    by_indicator_type = body["by_indicator_type"]
    assert len(by_indicator_type) == 2, body
    ip_rollup = next(
        row for row in by_indicator_type if row["indicator_type"] == "ip"
    )
    assert ip_rollup["distinct_indicators"] == 2, body
    assert ip_rollup["distinct_sources"] == 2, body
    assert ip_rollup["aggregator_refs"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)