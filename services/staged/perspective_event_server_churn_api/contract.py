"""Acceptance self-test for the perspective event server churn API."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, Perspective, PerspectiveEvent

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
    try:
        session.add(McpServerRegistry(server_id="srv-volatile", name="Volatile Server"))
        session.add(McpServerRegistry(server_id="srv-mixed", name="Mixed Server"))
        session.add(McpServerRegistry(server_id="srv-stable", name="Stable Server"))

        session.add(
            Perspective(
                id=1,
                name="Analyst Perspective",
                created_by="contract-test",
                facet_filters={},
                created_at=now,
            )
        )
        session.add(
            Perspective(
                id=2,
                name="Operations Perspective",
                created_by="contract-test",
                facet_filters={},
                created_at=now,
            )
        )

        session.add_all(
            [
                PerspectiveEvent(
                    id=1,
                    perspective_id=1,
                    server_id="srv-volatile",
                    change_type="tier_up",
                    old_tier="LOW",
                    new_tier="MEDIUM",
                    seen=True,
                    created_at=now,
                ),
                PerspectiveEvent(
                    id=2,
                    perspective_id=1,
                    server_id="srv-volatile",
                    change_type="tier_down",
                    old_tier="MEDIUM",
                    new_tier="LOW",
                    seen=True,
                    created_at=now,
                ),
                PerspectiveEvent(
                    id=3,
                    perspective_id=2,
                    server_id="srv-volatile",
                    change_type="tier_up",
                    old_tier="LOW",
                    new_tier="HIGH",
                    seen=True,
                    created_at=now,
                ),
                PerspectiveEvent(
                    id=4,
                    perspective_id=1,
                    server_id="srv-mixed",
                    change_type="tier_up",
                    old_tier="LOW",
                    new_tier="MEDIUM",
                    seen=True,
                    created_at=now,
                ),
                PerspectiveEvent(
                    id=5,
                    perspective_id=2,
                    server_id="srv-mixed",
                    change_type="tier_down",
                    old_tier="MEDIUM",
                    new_tier="LOW",
                    seen=True,
                    created_at=now,
                ),
                PerspectiveEvent(
                    id=6,
                    perspective_id=2,
                    server_id="srv-stable",
                    change_type="tier_up",
                    old_tier="LOW",
                    new_tier="MEDIUM",
                    seen=True,
                    created_at=now,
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

    client = TestClient(app)
    response = client.get("/api/perspective/churn")
    assert response.status_code == 200, response.text
    body = response.json()

    assert len(body["perspectives"]) == 2, body
    top_server = body["servers"][0]
    assert top_server["server_id"] == "srv-volatile", body
    assert top_server["change_count"] == 3, body
    assert top_server["tier_up_count"] == 2, body
    assert top_server["tier_down_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)