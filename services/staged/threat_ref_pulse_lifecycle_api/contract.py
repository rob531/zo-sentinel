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
    from app.models import Base, ThreatIntelRef

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    old = now - timedelta(days=45)

    session = testing_session()
    session.add_all(
        [
            ThreatIntelRef(
                id=1,
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-a",
                pulse_name="Pulse A",
                pulse_created=old,
                is_aggregator=True,
                source="seed",
                source_url="https://example.invalid/pulse-a",
                fetched_at=now,
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="domain",
                indicator_value="example.invalid",
                pulse_id="pulse-a",
                pulse_name="Pulse A",
                pulse_created=old,
                is_aggregator=True,
                source="seed",
                source_url="https://example.invalid/pulse-a",
                fetched_at=now - timedelta(hours=1),
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="ip",
                indicator_value="198.51.100.1",
                pulse_id="pulse-b",
                pulse_name="Pulse B",
                pulse_created=now - timedelta(days=2),
                is_aggregator=False,
                source="seed",
                source_url="https://example.invalid/pulse-b",
                fetched_at=now - timedelta(hours=2),
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/threat-refs/pulse-lifecycle")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_indicators"] == 3, body
    assert body["distinct_pulses"] == 2, body
    assert body["aggregator_pulses"] == 1, body
    assert len(body["pulses"]) == 2, body

    pulses = {pulse["pulse_id"]: pulse for pulse in body["pulses"]}
    assert pulses["pulse-a"]["indicators"] == 2, body
    assert pulses["pulse-b"]["indicators"] == 1, body
    assert pulses["pulse-a"]["is_aggregator"] is True, body
    assert pulses["pulse-b"]["is_aggregator"] is False, body
    assert isinstance(pulses["pulse-a"]["age_days"], int), body
    assert isinstance(pulses["pulse-a"]["stale"], bool), body
    assert isinstance(pulses["pulse-b"]["age_days"], int), body
    assert isinstance(pulses["pulse-b"]["stale"], bool), body

    empty_session = testing_session()
    empty_session.query(ThreatIntelRef).delete()
    empty_session.commit()
    empty_session.close()

    empty_response = client.get("/api/threat-refs/pulse-lifecycle")
    assert empty_response.status_code == 200, empty_response.text
    empty_body = empty_response.json()
    assert empty_body["total_indicators"] == 0, empty_body
    assert empty_body["distinct_pulses"] == 0, empty_body
    assert empty_body["aggregator_pulses"] == 0, empty_body
    assert empty_body["pulses"] == [], empty_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)