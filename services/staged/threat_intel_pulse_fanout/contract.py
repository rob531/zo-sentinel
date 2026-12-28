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

    s = TestingSession()
    s.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="p1",
                pulse_name="Pulse One",
                pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                is_aggregator=False,
                source="cert",
                source_url="https://example.test/p1/1",
                fetched_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="p1",
                pulse_name="Pulse One",
                pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                is_aggregator=False,
                source="cert",
                source_url="https://example.test/p1/2",
                fetched_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="bad.example.test",
                pulse_id="p1",
                pulse_name="Pulse One",
                pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                is_aggregator=True,
                source="cert",
                source_url="https://example.test/p1/3",
                fetched_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="198.51.100.1",
                pulse_id="p2",
                pulse_name="Pulse Two",
                pulse_created=datetime(2024, 1, 5, tzinfo=timezone.utc),
                is_aggregator=False,
                source="cert",
                source_url="https://example.test/p2/1",
                fetched_at=datetime(2024, 1, 6, tzinfo=timezone.utc),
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
    response = client.get("/api/threat-intel/pulse-fanout")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_refs"] == 4, body
    p1 = next(pulse for pulse in body["pulses"] if pulse["pulse_id"] == "p1")
    assert p1["indicator_count"] == 3, body

    buckets = {entry["bucket"]: entry["count"] for entry in body["fanout_buckets"]}
    assert buckets["1"] == 1, body
    assert buckets["2-5"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)