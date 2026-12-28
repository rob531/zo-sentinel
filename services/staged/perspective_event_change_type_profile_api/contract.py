"""Acceptance self-test for the perspective event change-type profile service."""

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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            PerspectiveEvent(
                id=1,
                perspective_id=1,
                server_id="srv-1",
                change_type="added",
                old_tier=None,
                new_tier="HIGH",
                seen=True,
            ),
            PerspectiveEvent(
                id=2,
                perspective_id=1,
                server_id="srv-2",
                change_type="added",
                old_tier=None,
                new_tier="MEDIUM",
                seen=True,
            ),
            PerspectiveEvent(
                id=3,
                perspective_id=1,
                server_id="srv-3",
                change_type="removed",
                old_tier="LOW",
                new_tier=None,
                seen=True,
            ),
            PerspectiveEvent(
                id=4,
                perspective_id=1,
                server_id="srv-4",
                change_type="removed",
                old_tier="HIGH",
                new_tier=None,
                seen=False,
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
    response = client.get("/api/perspectives/change-type-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 4, body
    assert len(body["change_types"]) == 2, body
    assert body["unseen_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)