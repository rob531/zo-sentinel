from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="contract-server-1",
                registry_source="community",
                name="Contract Server One",
                first_seen=now,
                last_seen=now,
            ),
            McpServerRegistry(
                server_id="contract-server-2",
                registry_source="official",
                name="Contract Server Two",
                first_seen=now,
                last_seen=now,
            ),
            McpServerRegistry(
                server_id="contract-server-3",
                registry_source="partner",
                name="Contract Server Three",
                first_seen=now,
                last_seen=now,
            ),
            McpServerRegistry(
                server_id="contract-server-4",
                registry_source=None,
                name="Contract Server Four",
                first_seen=now,
                last_seen=now,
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

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_get_session

    client = TestClient(application)
    response = client.get(
        "/api/registry/sources/mix",
        params={"include_empty": "true"},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 4, body

    sources = body["sources"]
    assert len(sources) == 4, body
    assert sum(1 for item in sources if item["registry_source"] == "UNKNOWN") == 1, body
    assert sum(1 for item in sources if item["registry_source"] != "UNKNOWN") == 3, body
    assert abs(sum(item["share_pct"] for item in sources) - 100.0) <= 0.01, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)