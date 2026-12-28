"""Acceptance self-test for registry_dwell_time_distribution."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add(
        McpServerRegistry(
            server_id="dwell-0",
            name="Dwell 0",
            registry_source="source-a",
            risk_tier="HIGH",
            first_seen=now,
            last_seen=now,
            last_assessed=now,
            last_scanned=now,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="dwell-10",
            name="Dwell 10",
            registry_source="source-a",
            risk_tier="MEDIUM",
            first_seen=now - timedelta(days=10),
            last_seen=now - timedelta(days=10),
            last_assessed=now - timedelta(days=10),
            last_scanned=now - timedelta(days=10),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="dwell-400",
            name="Dwell 400",
            registry_source="source-b",
            risk_tier="LOW",
            first_seen=now - timedelta(days=400),
            last_seen=now - timedelta(days=400),
            last_assessed=now - timedelta(days=400),
            last_scanned=now - timedelta(days=400),
        )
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

    response = TestClient(app).get("/api/registry/dwell-time-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["servers_total"] == 3, body
    assert sum(item["count"] for item in body["dwell_buckets"]) == 3, body
    assert sum(item["count"] for item in body["inactivity_buckets"]) == 3, body

    dwell_buckets = {item["bucket"]: item["count"] for item in body["dwell_buckets"]}
    assert dwell_buckets["365d+"] == 1, body

    source_a = next(
        item for item in body["by_source"] if item["registry_source"] == "source-a"
    )
    assert round(source_a["median_dwell_days"], 1) == 5.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)