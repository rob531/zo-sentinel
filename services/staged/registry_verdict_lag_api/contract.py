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
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    base = datetime(2024, 1, 1, 12, 0, 0)
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-1",
                name="Server 1",
                first_seen=base,
                last_assessed=base + timedelta(hours=1),
                last_seen=base + timedelta(hours=1),
                verdict="SAFE",
                risk_tier="LOW",
                scan_count=1,
                registry_source="alpha",
            ),
            McpServerRegistry(
                server_id="srv-2",
                name="Server 2",
                first_seen=base,
                last_assessed=base + timedelta(hours=5),
                last_seen=base + timedelta(hours=5),
                verdict="SAFE",
                risk_tier="LOW",
                scan_count=1,
                registry_source="alpha",
            ),
            McpServerRegistry(
                server_id="srv-3",
                name="Server 3",
                first_seen=base,
                last_assessed=base + timedelta(hours=25),
                last_seen=base + timedelta(hours=25),
                verdict="RISKY",
                risk_tier="HIGH",
                scan_count=1,
                registry_source="beta",
            ),
            McpServerRegistry(
                server_id="srv-4",
                name="Server 4",
                first_seen=base,
                last_assessed=base + timedelta(hours=49),
                last_seen=base + timedelta(hours=49),
                verdict="RISKY",
                risk_tier="HIGH",
                scan_count=1,
                registry_source="beta",
            ),
            McpServerRegistry(
                server_id="srv-5",
                name="Server 5",
                first_seen=base,
                last_seen=base + timedelta(hours=2),
                verdict=None,
                risk_tier="UNKNOWN",
                scan_count=0,
                registry_source="gamma",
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
    response = client.get("/api/registry/verdict-lag?bucket_hours=24")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 5, body
    assert body["never_assessed"] == 1, body
    assert any(bucket["count"] > 0 for bucket in body["buckets"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)