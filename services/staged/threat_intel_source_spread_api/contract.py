"""Acceptance self-test for the threat intelligence source spread API."""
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
                source="Primary Feed",
                source_url="https://intel.example/1",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.com",
                pulse_id="pulse-2",
                source="Primary Feed",
                source_url="https://intel.example/2",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-3",
                source="Primary Feed",
                source_url="https://intel.example/3",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://malicious.example/path",
                pulse_id="pulse-4",
                source="Aggregator Feed",
                source_url="https://aggregator.example/4",
                is_aggregator=True,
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

    with TestClient(app) as client:
        response = client.get("/api/threat-intel/source-spread")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total_refs"] == 4, body
    assert abs(body["aggregator_ratio"] - 0.25) <= 1e-6, body
    assert len(body["sources"]) == 2, body
    assert body["sources"][0]["count"] == 3, body
    assert len(body["indicator_types"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)