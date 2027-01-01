"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.threat_ref_aggregator_share_api.contract` -- and a
zero exit is the proof that the service boots, mounts, serves 200, and returns a
schema-valid body over the REAL data layer (overridden to an in-memory SQLite
for hermeticity). A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.threat_ref_aggregator_share_api.contract
   ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Integer, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, ThreatIntelRef

    from .router import router

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    id_col = ThreatIntelRef.__table__.columns["id"]
    id_is_int = isinstance(id_col.type, Integer)

    now = datetime.utcnow()
    rows = [
        # (source, value, pulse_id, pulse_name, aggregator, fetched_at)
        ("otx", "1.2.3.4", "pulse-a", "OTX Pulse A", True, now - timedelta(days=1)),
        ("otx", "5.6.7.8", "pulse-a", "OTX Pulse A", True, now - timedelta(days=2)),
        ("otx", "9.10.11.12", "pulse-b", "OTX Pulse B", True, now - timedelta(days=3)),
        ("internal", "13.14.15.16", "pulse-c", "Internal Pulse C", True, now - timedelta(days=1)),
        ("internal", "17.18.19.20", "pulse-d", "Internal Pulse D", False, now - timedelta(days=4)),
        ("internal", "21.22.23.24", "pulse-d", "Internal Pulse D", False, now - timedelta(days=5)),
    ]

    s = TestingSession()
    for i, (source, value, pulse_id, pulse_name, is_agg, fetched) in enumerate(rows, start=1):
        kwargs = {
            "indicator_type": "ip",
            "indicator_value": value,
            "is_aggregator": is_agg,
            "pulse_id": pulse_id,
            "pulse_name": pulse_name,
            "source": source,
            "source_url": "https://example.invalid/%s" % pulse_id,
            "fetched_at": fetched,
        }
        try:
            kwargs["id"] = i
        except Exception:  # noqa: BLE001
            pass
        if not id_is_int:
            kwargs["id"] = uuid4().hex
        s.add(ThreatIntelRef(**kwargs))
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
    r = c.get("/api/threat-intel/aggregator-share", params={"days": 30})
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["days"] == 30, body
    assert body["total_indicators"] == 6, body
    assert body["aggregator_indicators"] == 4, body
    assert abs(float(body["aggregator_share"]) - (4 / 6)) < 1e-6, body
    assert body["distinct_pulses"] == 4, body
    by_source = body["by_source"]
    assert len(by_source) == 2, body
    for entry in by_source:
        assert entry["source"] in ("otx", "internal"), body
        assert abs(float(entry["aggregator_share"]) - (
            entry["aggregator_indicators"] / entry["indicators"])) < 1e-6, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)