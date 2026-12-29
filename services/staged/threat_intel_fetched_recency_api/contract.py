"""Acceptance self-test for threat_intel_fetched_recency_api."""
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
    session = testing_session()
    try:
        session.add(
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Example pulse",
                pulse_created=now - timedelta(days=3),
                is_aggregator=True,
                source="example",
                source_url="https://example.test/1",
                fetched_at=now - timedelta(days=1),
            )
        )
        session.add(
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-1",
                pulse_name="Example pulse",
                pulse_created=now - timedelta(days=3),
                is_aggregator=False,
                source="example",
                source_url="https://example.test/2",
                fetched_at=now - timedelta(days=1),
            )
        )
        session.add(
            ThreatIntelRef(
                indicator_type="hash",
                indicator_value="abc123",
                pulse_id="pulse-2",
                pulse_name="Second pulse",
                pulse_created=now - timedelta(days=3),
                is_aggregator=False,
                source="example",
                source_url="https://example.test/3",
                fetched_at=now - timedelta(days=2),
            )
        )
        session.commit()
    finally:
        session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get(
        "/api/threat-intel/fetched-recency",
        params={"days": 30},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert len(body["by_day"]) == 2, body
    split = body["aggregator_split"]
    assert split["aggregator"] + split["non_aggregator"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)