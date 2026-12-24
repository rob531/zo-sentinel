"""Acceptance self-test for the perspective event tier transitions service."""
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
                id=1,
                perspective_id=1,
                server_id="server-1",
                change_type="TIER_CHANGE",
                old_tier=None,
                new_tier="HIGH",
                seen=True,
            ),
            PerspectiveEvent(
                id=2,
                perspective_id=1,
                server_id="server-2",
                change_type="TIER_CHANGE",
                old_tier="LOW",
                new_tier="HIGH",
                seen=False,
            ),
            PerspectiveEvent(
                id=3,
                perspective_id=2,
                server_id="server-1",
                change_type="FIRST_SEEN",
                old_tier=None,
                new_tier="LOW",
                seen=True,
            ),
            PerspectiveEvent(
                id=4,
                perspective_id=2,
                server_id="server-3",
                change_type="TIER_CHANGE",
                old_tier="HIGH",
                new_tier="MEDIUM",
                seen=True,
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
    response = client.get("/api/perspective-events/tier-transitions")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["totals"]["events"] == 4, body
    assert any(
        transition["from_tier"] == "NONE"
        for transition in body["transitions"]
    ), body
    assert body["totals"]["unseen"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)