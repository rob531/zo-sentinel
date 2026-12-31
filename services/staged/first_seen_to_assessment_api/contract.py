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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="contract-30m",
                name="30-minute assessment",
                first_seen=now - timedelta(minutes=30),
                last_assessed=now,
                last_scanned=now,
            ),
            McpServerRegistry(
                server_id="contract-5h",
                name="5-hour assessment",
                first_seen=now - timedelta(hours=5),
                last_assessed=now,
                last_scanned=now,
            ),
            McpServerRegistry(
                server_id="contract-3d",
                name="3-day assessment",
                first_seen=now - timedelta(days=3),
                last_assessed=now,
                last_scanned=now,
            ),
            McpServerRegistry(
                server_id="contract-10d",
                name="10-day assessment",
                first_seen=now - timedelta(days=10),
                last_assessed=now,
                last_scanned=now,
            ),
            McpServerRegistry(
                server_id="contract-never",
                name="Never assessed",
                first_seen=now - timedelta(hours=1),
                last_assessed=None,
                last_scanned=now,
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

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/registry/first-seen-to-assessment")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 5, body
        assert body["never_assessed"] == 1, body
        assert sum(item["count"] for item in body["bands"]) == 5, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)