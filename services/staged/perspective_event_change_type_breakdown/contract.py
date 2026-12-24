"""Acceptance self-test for the perspective event change-type breakdown service."""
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
                perspective_id=101,
                server_id="server-upgrade-1",
                change_type="tier_change",
                old_tier="TRUSTED_GENERAL",
                new_tier="HIGH_RISK_ISOLATED",
                seen=True,
            ),
            PerspectiveEvent(
                id=2,
                perspective_id=102,
                server_id="server-upgrade-2",
                change_type="tier_change",
                old_tier="TRUSTED_GENERAL",
                new_tier="HIGH_RISK_ISOLATED",
                seen=False,
            ),
            PerspectiveEvent(
                id=3,
                perspective_id=103,
                server_id="server-downgrade-1",
                change_type="tier_reversal",
                old_tier="HIGH_RISK_ISOLATED",
                new_tier="TRUSTED_GENERAL",
                seen=True,
            ),
            PerspectiveEvent(
                id=4,
                perspective_id=104,
                server_id="server-metadata-1",
                change_type="metadata_change",
                old_tier=None,
                new_tier=None,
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
    response = client.get("/api/perspectives/event-change-types")
    assert response.status_code == 200, response.text
    body = response.json()

    assert len(body["change_types"]) >= 3, body

    tier_change = next(
        item for item in body["change_types"] if item["change_type"] == "tier_change"
    )
    assert tier_change["unseen_count"] >= 1, body

    upgrade = next(
        transition
        for transition in tier_change["tier_transitions"]
        if transition["old_tier"] == "TRUSTED_GENERAL"
        and transition["new_tier"] == "HIGH_RISK_ISOLATED"
    )
    assert upgrade["count"] == 2, body
    assert body["total_events"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)