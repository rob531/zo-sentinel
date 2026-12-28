"""Acceptance self-test for the perspective event change distribution service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, PerspectiveEvent, PerspectiveSnapshot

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
                server_id="server-1",
                change_type="tier_change",
                old_tier=None,
                new_tier=None,
                seen=True,
            ),
            PerspectiveEvent(
                perspective_id=1,
                server_id="server-2",
                change_type="tier_change",
                old_tier="TRUSTED_GENERAL",
                new_tier="CAUTION_LIMITED",
                seen=False,
            ),
            PerspectiveEvent(
                perspective_id=1,
                server_id="server-3",
                change_type="added",
                old_tier=None,
                new_tier=None,
                seen=True,
            ),
            PerspectiveEvent(
                perspective_id=1,
                server_id="server-4",
                change_type="added",
                old_tier=None,
                new_tier=None,
                seen=True,
            ),
            PerspectiveSnapshot(perspective_id=1),
            PerspectiveSnapshot(perspective_id=1),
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
    response = client.get("/api/perspective-event-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_events"] == 4, body
    assert body["unseen_events"] == 1, body
    assert body["tier_transitions"] == [
        {
            "old_tier": "TRUSTED_GENERAL",
            "new_tier": "CAUTION_LIMITED",
            "count": 1,
        }
    ], body
    assert body["snapshot_count"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)