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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Pulse 1",
                is_aggregator=True,
                source="aggregator-source",
                source_url="https://aggregator.example/1",
                fetched_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-2",
                pulse_name="Pulse 2",
                is_aggregator=True,
                source="aggregator-source",
                source_url="https://aggregator.example/2",
                fetched_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-3",
                pulse_name="Pulse 3",
                is_aggregator=False,
                source="direct-source",
                source_url="https://direct.example/1",
                fetched_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.3",
                pulse_id="pulse-4",
                pulse_name="Pulse 4",
                is_aggregator=False,
                source="direct-source",
                source_url="https://direct.example/2",
                fetched_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
            ),
        ]
    )
    session.commit()
    session.close()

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
    response = client.get("/api/threat-intel/aggregator-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["totals"]["indicators"] == 4, body
    assert body["totals"]["aggregator"] == 2, body
    assert body["totals"]["direct"] == 2, body
    assert body["totals"]["distinct_sources"] == 2, body
    assert any(item["direct"] == 2 for item in body["indicator_types"]), body
    assert len(body["indicator_types"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)