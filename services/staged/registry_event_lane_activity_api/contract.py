from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta, timezone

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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    today = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)

    session = TestingSession()
    try:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-alpha",
                    version="1.0.0",
                    server_id="server-alpha-1",
                    published_at=today,
                    observed_at=today,
                    remote_host="registry-alpha.example",
                    remote_path="/alpha/one",
                    registry_type="npm",
                    ecosystem="npm",
                    package="alpha-one",
                    source="registry",
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-alpha",
                    version="1.1.0",
                    server_id="server-alpha-2",
                    published_at=yesterday,
                    observed_at=yesterday,
                    remote_host="registry-alpha.example",
                    remote_path="/alpha/two",
                    registry_type="npm",
                    ecosystem="npm",
                    package="alpha-two",
                    source="registry",
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-beta",
                    version="2.0.0",
                    server_id="server-beta-1",
                    published_at=today,
                    observed_at=today,
                    remote_host="registry-beta.example",
                    remote_path="/beta/one",
                    registry_type="pypi",
                    ecosystem="pypi",
                    package="beta-one",
                    source="registry",
                ),
            ]
        )
        session.commit()
    finally:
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

    with TestClient(app) as client:
        response = client.get("/api/registry/events/lane-activity?days=7")
        assert response.status_code == 200, response.text

        body = response.json()
        assert body["days"] == 7, body
        assert body["registries"], body
        assert body["ecosystems"], body
        assert body["series"], body

        alpha = next(
            item for item in body["registries"] if item["registry_name"] == "registry-alpha"
        )
        assert alpha["event_count"] == 2, body
        assert alpha["distinct_servers"] == 2, body
        assert len(body["series"]) == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)