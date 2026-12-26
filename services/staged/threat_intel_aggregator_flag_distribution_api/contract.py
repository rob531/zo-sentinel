"""Acceptance self-test for the threat intel aggregator flag distribution API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import ThreatIntelRef

    from .router import router

    # The service treats NULL aggregator flags as directly collected indicators.
    # Make the test table accept that value even when the live schema declares
    # the column NOT NULL; the production table remains unchanged.
    aggregator_column = ThreatIntelRef.__table__.columns["is_aggregator"]
    aggregator_column.nullable = True

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(eng, checkfirst=True)
    TestingSession = sessionmaker(
        bind=eng,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    session = TestingSession()
    session.add_all(
        [
            ThreatIntelRef(
                id=1,
                indicator_type="ipv4",
                indicator_value="192.0.2.1",
                is_aggregator=True,
                pulse_id=1,
                source="aggregator-a",
                source_url="https://aggregator-a.example/ipv4/192.0.2.1",
            ),
            ThreatIntelRef(
                id=2,
                indicator_type="ipv4",
                indicator_value="192.0.2.2",
                is_aggregator=False,
                pulse_id=1,
                source="direct-a",
                source_url="https://direct-a.example/ipv4/192.0.2.2",
            ),
            ThreatIntelRef(
                id=3,
                indicator_type="domain",
                indicator_value="example-one.test",
                is_aggregator=None,
                pulse_id=2,
                source="direct-b",
                source_url="https://direct-b.example/domain/example-one.test",
            ),
            ThreatIntelRef(
                id=4,
                indicator_type="domain",
                indicator_value="example-two.test",
                is_aggregator=False,
                pulse_id=2,
                source="direct-c",
                source_url="https://direct-c.example/domain/example-two.test",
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
    response = client.get("/api/threat-intel/aggregator-flag-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body

    buckets = {bucket["indicator_type"]: bucket for bucket in body["buckets"]}
    assert sum(bucket["total"] for bucket in body["buckets"]) == 4, body

    ipv4 = buckets["ipv4"]
    assert ipv4["aggregator"] == 1, body
    assert ipv4["direct"] == 1, body

    domain = buckets["domain"]
    assert domain["direct"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)