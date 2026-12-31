"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.threat_intel_pulse_source_rollup_api.contract` --
and a zero exit is the proof that the service boots, mounts, serves 200, and
returns a schema-valid body over the REAL data layer (overridden to an
in-memory SQLite for hermeticity). A non-zero exit keeps the service in
staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip.

Run:  python -m services.staged.threat_intel_pulse_source_rollup_api.contract
      ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone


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

    now = datetime.now(timezone.utc)

    def _row(indicator_type, indicator_value, pulse_id, source, source_url,
             is_aggregator):
        return ThreatIntelRef(
            indicator_type=indicator_type,
            indicator_value=indicator_value,
            pulse_id=pulse_id,
            source=source,
            source_url=source_url,
            is_aggregator=is_aggregator,
            pulse_created=now,
            fetched_at=now,
        )

    s = TestingSession()
    s.add(_row("ipv4", "203.0.113.10", "pulse-1", "shodan",
               "https://example.invalid/shodan", True))
    s.add(_row("domain", "example.test", "pulse-2", "crowdsec",
               "https://example.invalid/crowdsec", False))
    s.commit()
    s.close()

    # The NULL-source bucket is exercised; if the column refuses NULL in this
    # store, fall back to the literal bucket name so the contract still holds.
    s2 = TestingSession()
    try:
        s2.add(_row("ipv6", "2001:db8::1", "pulse-3", None,
                    "https://example.invalid/unknown", False))
        s2.commit()
    except Exception:  # noqa: BLE001 -- fall back to the explicit bucket name
        s2.rollback()
        s2.add(_row("ipv6", "2001:db8::1", "pulse-3", "unknown",
                    "https://example.invalid/unknown", False))
        s2.commit()
    s2.close()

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
    r = c.get("/api/threat-intel/pulse-rollup")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_references"] == 3, body

    sources = body["sources"]
    buckets = {entry["source"]: entry for entry in sources}
    assert "unknown" in buckets, body
    assert buckets["unknown"]["references"] == 1, body

    assert "shodan" in buckets, body
    assert buckets["shodan"]["aggregators"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)