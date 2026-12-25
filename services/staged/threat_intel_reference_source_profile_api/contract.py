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
            indicator_type="ipv4",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            pulse_name="Primary feed",
            is_aggregator=True,
            source="alpha",
            source_url="https://intel.example/alpha/1",
            fetched_at=now - timedelta(days=1),
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example-one.test",
            pulse_id="pulse-1",
            pulse_name="Primary feed",
            is_aggregator=False,
            source="alpha",
            source_url="https://intel.example/alpha/2",
            fetched_at=now - timedelta(days=2),
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="ipv4",
            indicator_value="198.51.100.7",
            pulse_id="pulse-2",
            pulse_name="Secondary feed",
            is_aggregator=False,
            source="beta",
            source_url="https://intel.example/beta/1",
            fetched_at=now - timedelta(days=3),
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

    with TestClient(app) as client:
        response = client.get("/api/threat-intel/source-profile")
        assert response.status_code == 200, response.text
        body = response.json()

        assert set(body) == {"days", "total", "sources"}, body
        assert body["days"] == 30, body
        assert body["total"] == 3, body
        assert isinstance(body["sources"], list), body
        assert len(body["sources"]) == 2, body

        counts = [entry["count"] for entry in body["sources"]]
        assert counts == sorted(counts, reverse=True), body

        for entry in body["sources"]:
            assert set(entry) == {
                "source",
                "count",
                "aggregator_count",
                "distinct_indicators",
                "latest_fetched_at",
            }, entry
            assert isinstance(entry["source"], str), entry
            assert isinstance(entry["count"], int), entry
            assert isinstance(entry["aggregator_count"], int), entry
            assert isinstance(entry["distinct_indicators"], int), entry
            assert entry["latest_fetched_at"] is None or isinstance(
                entry["latest_fetched_at"], str
            ), entry

        alpha = next(entry for entry in body["sources"] if entry["source"] == "alpha")
        assert alpha["count"] == 2, body
        assert alpha["aggregator_count"] == 1, body
        assert alpha["distinct_indicators"] == 2, body
        assert alpha["latest_fetched_at"] is not None, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)