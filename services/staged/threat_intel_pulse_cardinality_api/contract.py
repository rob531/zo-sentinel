"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This self-test boots the service with a local in-memory SQLite database,
overrides the real session dependency, and verifies the response contract.

Run:  python -m services.staged.threat_intel_pulse_cardinality_api.contract
"""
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

    session = TestingSession()
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Initial access",
                pulse_created=datetime(2024, 1, 1, tzinfo=timezone.utc),
                is_aggregator=True,
                source="feed-a",
                source_url="https://example.invalid/1",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-1",
                pulse_name="Initial access",
                pulse_created=datetime(2024, 1, 2, tzinfo=timezone.utc),
                is_aggregator=True,
                source="feed-a",
                source_url="https://example.invalid/2",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-2",
                pulse_name="Credential campaign",
                pulse_created=datetime(2024, 1, 3, tzinfo=timezone.utc),
                is_aggregator=False,
                source="feed-b",
                source_url="https://example.invalid/3",
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://bad.test/a",
                pulse_id="pulse-2",
                pulse_name="Credential campaign",
                pulse_created=datetime(2024, 1, 4, tzinfo=timezone.utc),
                is_aggregator=False,
                source="feed-b",
                source_url="https://example.invalid/4",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="bad.test",
                pulse_id="pulse-3",
                pulse_name="Recent activity",
                pulse_created=None,
                is_aggregator=False,
                source="feed-c",
                source_url="https://example.invalid/5",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="198.51.100.1",
                pulse_id="pulse-3",
                pulse_name="Recent activity",
                pulse_created=datetime(2024, 1, 6, tzinfo=timezone.utc),
                is_aggregator=False,
                source="feed-c",
                source_url="https://example.invalid/6",
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://bad.test/b",
                pulse_id="pulse-3",
                pulse_name="Recent activity",
                pulse_created=datetime(2024, 1, 7, tzinfo=timezone.utc),
                is_aggregator=False,
                source="feed-c",
                source_url="https://example.invalid/7",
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
    response = client.get("/api/threat-intel/pulse-cardinality")
    assert response.status_code == 200, response.text
    body = response.json()

    expected_keys = {
        "pulse_ids",
        "pulse_names",
        "sources",
        "indicator_types",
        "total_refs",
        "aggregator_refs",
        "direct_refs",
        "oldest_pulse_created",
        "newest_pulse_created",
        "median_age_days",
    }
    assert set(body) == expected_keys, body
    assert body["total_refs"] == 7, body
    assert body["pulse_ids"] == 3, body
    assert body["aggregator_refs"] == 2, body
    assert isinstance(body["median_age_days"], float), body
    assert body["median_age_days"] >= 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)