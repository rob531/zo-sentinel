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

Run:  python -m services._exemplar.contract   ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpRegistryEvent

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow().replace(microsecond=0)
    lag_events = [
        (1, 0),
        (10, 0),
        (30, 0),
        (59, 0),
    ]

    s = TestingSession()
    for index, (lag_minutes, _) in enumerate(lag_events, start=1):
        published_at = now - timedelta(minutes=lag_minutes)
        observed_at = published_at + timedelta(minutes=lag_minutes)
        s.add(
            McpRegistryEvent(
                registry_name="seeded-registry",
                version="1.0.%d" % index,
                published_at=published_at,
                observed_at=observed_at,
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

    client = TestClient(app)
    response = client.get("/api/registry-events/publish-lag")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 4, body

    registry = next(
        item
        for item in body["by_registry"]
        if item["registry_name"] == "seeded-registry"
    )
    bucket = next(
        item for item in registry["buckets"] if item["bucket"] == "0-1h"
    )
    assert bucket["count"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)