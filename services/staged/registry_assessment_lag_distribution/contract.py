from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime(2024, 1, 1, 12, 0, 0)
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-alpha-1",
                name="Alpha 1",
                registry_source="alpha",
                first_seen=now,
                last_assessed=now + timedelta(minutes=30),
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-alpha-2",
                name="Alpha 2",
                registry_source="alpha",
                first_seen=now,
                last_assessed=now + timedelta(days=2),
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-alpha-3",
                name="Alpha 3",
                registry_source="alpha",
                first_seen=now,
                last_assessed=now + timedelta(days=40),
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-beta-1",
                name="Beta 1",
                registry_source="beta",
                first_seen=now,
                last_assessed=None,
                risk_tier="LOW",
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
    response = client.get("/api/registry/assessment-lag")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body

    sources = {source["registry_source"]: source for source in body["sources"]}
    assert set(sources) == {"alpha", "beta"}, body
    assert sources["alpha"]["assessed"] == 3, body
    assert sources["alpha"]["never_assessed"] == 0, body
    assert sources["alpha"]["buckets"][">30d"] == 1, body
    assert sources["beta"]["assessed"] == 0, body
    assert sources["beta"]["never_assessed"] == 1, body
    assert sources["alpha"]["median_lag_seconds"] == 2 * 24 * 60 * 60, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)