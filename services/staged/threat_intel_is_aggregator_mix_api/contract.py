"""Acceptance self-test for the threat-intel aggregator mix API."""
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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    session = testing_session()
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Pulse One",
                is_aggregator=True,
                source="alpha",
                source_url="https://intel.example/1",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-2",
                pulse_name="Pulse Two",
                is_aggregator=False,
                source="alpha",
                source_url="https://intel.example/2",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.com",
                pulse_id="pulse-3",
                pulse_name="Pulse Three",
                is_aggregator=True,
                source="beta",
                source_url="https://intel.example/3",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-4",
                pulse_name="Pulse Four",
                is_aggregator=False,
                source="beta",
                source_url="https://intel.example/4",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.net",
                pulse_id="pulse-5",
                pulse_name="Pulse Five",
                is_aggregator=False,
                source="beta",
                source_url="https://intel.example/5",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.3",
                pulse_id="pulse-6",
                pulse_name="Pulse Six",
                is_aggregator=False,
                source="alpha",
                source_url="https://intel.example/6",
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

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(that_app)
    response = client.get("/api/threat-intel/aggregator-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_refs"] == 6, body
    assert body["aggregator_count"] == 2, body
    assert body["direct_count"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)