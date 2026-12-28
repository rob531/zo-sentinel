"""Acceptance self-test for the threat intelligence aggregator profile API."""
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
    session.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.com",
            pulse_id="pulse-1",
            pulse_name="First pulse",
            source="source-a",
            source_url="https://source-a.example",
            is_aggregator=True,
        )
    )
    session.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-2",
            pulse_name="Second pulse",
            source="source-a",
            source_url="https://source-a.example",
            is_aggregator=False,
        )
    )
    session.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="example.org",
            pulse_id="pulse-2",
            pulse_name="Second pulse",
            source="source-b",
            source_url="https://source-b.example",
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
    response = client.get("/api/threat-intel/aggregator-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_refs"] == 3, body
    assert body["aggregator_refs"] == 1, body
    assert body["direct_refs"] == 2, body
    assert len(body["indicator_types"]) == 2, body
    assert sum(item["count"] for item in body["indicator_types"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)