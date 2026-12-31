"""Acceptance self-test for the registry ecosystem mix API.

Run with:
    python -m services.staged.registry_ecosystem_mix_api.contract
"""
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
    from app.models import Base, McpRegistryEvent

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpRegistryEvent(
                registry_name="npm",
                version="1.0.0",
                server_id="npm-server-1",
                registry_type="npm",
                ecosystem="npm",
                package="@example/server-one",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="npm",
                version="1.1.0",
                server_id="npm-server-2",
                registry_type="npm",
                ecosystem="npm",
                package="@example/server-two",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="pypi",
                version="2.0.0",
                server_id="pypi-server-1",
                registry_type="pypi",
                ecosystem="pypi",
                package="example-server",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="unknown",
                version="0.1.0",
                server_id="unknown-server-1",
                registry_type="unknown",
                ecosystem=None,
                package="unknown-package",
                source="registry",
                observed_at=now,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry/ecosystem-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 4, body

    ecosystems = {row["ecosystem"]: row for row in body["ecosystems"]}
    assert "npm" in ecosystems, body
    assert "unspecified" in ecosystems, body
    assert ecosystems["npm"]["events"] == 2, body
    assert ecosystems["npm"]["distinct_servers"] == 2, body
    assert ecosystems["pypi"]["events"] == 1, body
    assert ecosystems["unspecified"]["events"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)