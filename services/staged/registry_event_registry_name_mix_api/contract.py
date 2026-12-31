from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpRegistryEvent

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpRegistryEvent(
                registry_name="alpha",
                registry_type="npm",
                ecosystem="javascript",
                package="alpha-package",
                version="1.0.0",
                server_id="srv-alpha-1",
                observed_at=now - timedelta(days=1),
            ),
            McpRegistryEvent(
                registry_name="alpha",
                registry_type="npm",
                ecosystem="javascript",
                package="alpha-package",
                version="1.1.0",
                server_id="srv-alpha-2",
                observed_at=now - timedelta(days=2),
            ),
            McpRegistryEvent(
                registry_name="beta",
                registry_type="docker",
                ecosystem="containers",
                package="beta-package",
                version="2.0.0",
                server_id="srv-beta-1",
                observed_at=now - timedelta(days=3),
            ),
            McpRegistryEvent(
                registry_name="beta",
                registry_type="docker",
                ecosystem="containers",
                package="beta-package",
                version="2.1.0",
                server_id="srv-beta-1",
                observed_at=now - timedelta(days=4),
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry-events/registry-name-mix?days=30")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["days"] == 30, body
    assert body["total"] == 4, body
    assert len(body["by_registry"]) == 2, body
    alpha = next(item for item in body["by_registry"] if item["registry_name"] == "alpha")
    assert alpha["events"] == 2, body
    assert alpha["distinct_servers"] == 2, body
    assert sum(item["count"] for item in body["by_type"]) == 4, body
    assert sum(item["count"] for item in body["by_ecosystem"]) == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)