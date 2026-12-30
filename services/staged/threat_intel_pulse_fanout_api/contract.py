"""Acceptance self-test for the threat-intel pulse fanout API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="P1",
                pulse_name="P1",
                pulse_created=now,
                is_aggregator=True,
                source="source-a",
                source_url="https://source-a.example/1",
                fetched_at=now,
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example-one.test",
                pulse_id="P1",
                pulse_name="P1",
                pulse_created=now,
                is_aggregator=False,
                source="source-a",
                source_url="https://source-a.example/2",
                fetched_at=now,
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://example-two.test/path",
                pulse_id="P1",
                pulse_name="P1",
                pulse_created=now,
                is_aggregator=False,
                source="source-b",
                source_url="https://source-b.example/1",
                fetched_at=now,
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="P2",
                pulse_name="P2",
                pulse_created=now,
                is_aggregator=False,
                source="source-c",
                source_url="https://source-c.example/1",
                fetched_at=now,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/threat-intel/pulse-fanout")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_indicators"] == 4, body
    assert body["distinct_pulses"] == 2, body

    pulses = {pulse["pulse_name"]: pulse for pulse in body["pulses"]}
    assert pulses["P1"]["indicators"] == 3, body
    assert pulses["P1"]["aggregator_indicators"] == 1, body
    assert pulses["P1"]["sources"] == 2, body
    assert pulses["P1"]["indicator_types"] == ["domain", "ip", "url"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)