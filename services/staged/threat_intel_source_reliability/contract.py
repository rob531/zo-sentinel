"""Acceptance self-test for the threat-intel source-reliability service."""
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

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Example pulse",
                pulse_created=now,
                is_aggregator=False,
                source="alpha",
                source_url="https://alpha.example/feed",
                fetched_at=now,
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-1",
                pulse_name="Example pulse",
                pulse_created=now,
                is_aggregator=False,
                source="alpha",
                source_url="https://alpha.example/feed",
                fetched_at=now,
            ),
            ThreatIntelRef(
                indicator_type="hash",
                indicator_value="abc123",
                pulse_id="pulse-2",
                pulse_name="Second pulse",
                pulse_created=now,
                is_aggregator=True,
                source="beta",
                source_url="https://beta.example/feed",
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
    response = client.get("/api/threat-intel/source-reliability")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_sources"] == 2, body
    sources = {entry["source"]: entry for entry in body["sources"]}
    assert "alpha" in sources, body
    assert sources["alpha"]["indicators"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)