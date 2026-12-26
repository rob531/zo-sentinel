"""Acceptance self-test for the threat intel source distribution API."""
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
    session.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            pulse_name="Pulse One",
            source="alpha",
            source_url="https://alpha.example/1",
            is_aggregator=False,
        )
    )
    session.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="alpha.example",
            pulse_id="pulse-1",
            pulse_name="Pulse One",
            source="alpha",
            source_url="https://alpha.example/2",
            is_aggregator=True,
        )
    )
    session.add(
        ThreatIntelRef(
            indicator_type="url",
            indicator_value="https://alpha.example/3",
            pulse_id="pulse-1",
            pulse_name="Pulse One",
            source="alpha",
            source_url="https://alpha.example/3",
            is_aggregator=False,
        )
    )
    session.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id="pulse-2",
            pulse_name="Pulse Two",
            source="beta",
            source_url="https://beta.example/1",
            is_aggregator=False,
        )
    )
    session.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="beta.example",
            pulse_id="pulse-2",
            pulse_name="Pulse Two",
            source="beta",
            source_url="https://beta.example/2",
            is_aggregator=False,
        )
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
    response = client.get("/api/threat-intel/source-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 5, body
    sources = {item["source"]: item for item in body["sources"]}
    assert sources["alpha"]["count"] == 3, body
    assert sources["alpha"]["aggregator_count"] == 1, body
    assert sources["beta"]["count"] == 2, body
    assert sources["beta"]["aggregator_count"] == 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)