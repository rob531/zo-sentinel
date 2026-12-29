from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpServerRegistry(
            server_id="srv-duplicate-1",
            name="Acme Tool",
            registry_source="registry-a",
            risk_tier="HIGH",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-duplicate-2",
            name="Acme Tool",
            registry_source="registry-b",
            risk_tier="LOW",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-unique",
            name="Unique Tool",
            registry_source="registry-c",
            risk_tier="MEDIUM",
        )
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
    response = client.get("/api/registry/name-duplicates")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["duplicate_groups"] == 1, body
    assert body["rows_involved"] == 2, body
    assert len(body["groups"]) == 1, body

    group = body["groups"][0]
    assert group["name"].lower() == "acme tool", group
    assert len(group["server_ids"]) == 2, group
    assert len(group["risk_tiers"]) == 2, group
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)