"""Contract acceptance self-test for the threat-intel indicator rollup service."""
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
    TestingSession = sessionmaker(bind=eng, autoflush=False)

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        ThreatIntelRef(
            id=1,
            indicator_type="domain",
            indicator_value="example.org",
            pulse_id="pulse-1",
            pulse_name="Example pulse",
            is_aggregator=False,
            source="feed-alpha",
            source_url="https://feed-alpha.example/1",
            fetched_at=now,
        )
    )
    s.add(
        ThreatIntelRef(
            id=2,
            indicator_type="domain",
            indicator_value="malicious.example",
            pulse_id="pulse-2",
            pulse_name="Malicious pulse",
            is_aggregator=True,
            source="feed-alpha",
            source_url="https://feed-alpha.example/2",
            fetched_at=now,
        )
    )
    s.add(
        ThreatIntelRef(
            id=3,
            indicator_type="ip",
            indicator_value="192.0.2.10",
            pulse_id="pulse-3",
            pulse_name="IP pulse",
            is_aggregator=False,
            source="feed-beta",
            source_url="https://feed-beta.example/3",
            fetched_at=now,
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
    r = c.get("/api/threat-intel/indicator-rollup")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["days"] == 30, body
    assert body["total"] == 3, body
    assert any(
        item["indicator_type"] == "domain" and item["count"] == 2
        for item in body["by_indicator_type"]
    ), body
    assert body["by_source"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)