"""Acceptance self-test for the perspective event change-type distribution API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, PerspectiveEvent

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            PerspectiveEvent(
                perspective_id=1,
                server_id="srv1",
                change_type="tier_change",
                old_tier="LOW",
                new_tier="HIGH",
            ),
            PerspectiveEvent(
                perspective_id=1,
                server_id="srv2",
                change_type="tier_change",
                old_tier="MEDIUM",
                new_tier="HIGH",
            ),
            PerspectiveEvent(
                perspective_id=1,
                server_id="srv1",
                change_type="tier_change",
                old_tier="HIGH",
                new_tier="CRITICAL",
            ),
            PerspectiveEvent(
                perspective_id=1,
                server_id="srv3",
                change_type="server_added",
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

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = _override

    client = TestClient(test_app)
    response = client.get("/api/perspectives/events/change-type")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    change_types = {item["change_type"]: item for item in body["change_types"]}
    assert change_types["tier_change"]["count"] == 3, body
    assert change_types["tier_change"]["distinct_servers"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)