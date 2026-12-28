"""Acceptance self-test for the threat intelligence indicator summary API."""
from __future__ import annotations

import sys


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

    session = testing_session()
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                is_aggregator=False,
                source="seed",
                source_url="https://example.test/1",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                is_aggregator=False,
                source="seed",
                source_url="https://example.test/2",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.3",
                pulse_id="pulse-2",
                pulse_name="Pulse Two",
                is_aggregator=True,
                source="seed",
                source_url="https://example.test/3",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="malicious.example",
                pulse_id="pulse-2",
                pulse_name="Pulse Two",
                is_aggregator=False,
                source="seed",
                source_url="https://example.test/4",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="phishing.example",
                pulse_id="pulse-3",
                pulse_name="Pulse Three",
                is_aggregator=False,
                source="seed",
                source_url="https://example.test/5",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="c2.example",
                pulse_id="pulse-3",
                pulse_name="Pulse Three",
                is_aggregator=False,
                source="seed",
                source_url="https://example.test/6",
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
    response = client.get("/api/threat-intel/indicators/top")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_types"] == 2, body
    assert body["total_indicators"] == 6, body

    types = {item["indicator_type"]: item for item in body["types"]}
    assert types["ip"]["indicators"] == 3, body
    assert types["domain"]["indicators"] == 3, body
    assert types["ip"]["top_values"], body
    assert types["domain"]["top_values"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)