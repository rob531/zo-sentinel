"""Acceptance self-test for threat_intel_indicator_prefix_distribution."""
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
                indicator_type="url",
                indicator_value="https://a.example",
                pulse_id=1,
                pulse_name="pulse-1",
                source="contract",
                source_url="https://a.example",
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="http://b.example",
                pulse_id=2,
                pulse_name="pulse-2",
                source="contract",
                source_url="http://b.example",
            ),
            ThreatIntelRef(
                indicator_type="sha256",
                indicator_value="sha256:abc",
                pulse_id=3,
                pulse_name="pulse-3",
                source="contract",
                source_url="https://example.test/sha256/abc",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="ip:1.2.3.4",
                pulse_id=4,
                pulse_name="pulse-4",
                source="contract",
                source_url="https://example.test/ip/1.2.3.4",
            ),
            ThreatIntelRef(
                indicator_type="other",
                indicator_value="other-value",
                pulse_id=5,
                pulse_name="pulse-5",
                source="contract",
                source_url="https://example.test/other",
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
    response = client.get("/api/threat-intel/indicator-prefixes")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_refs"] == 5, body

    counts = {item["prefix"]: item["count"] for item in body["prefixes"]}
    assert counts["https://"] == 1, body
    assert counts["http://"] == 1, body
    assert counts["sha256:"] == 1, body
    assert counts["ip:"] == 1, body
    assert counts["other"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)