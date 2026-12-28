"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.perspective_event_transition_matrix.contract
"""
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

    s = TestingSession()
    s.add(
        PerspectiveEvent(
            perspective_id="perspective-upgrade",
            server_id="server-upgrade",
            change_type="UPGRADE",
            old_tier="LOW",
            new_tier="HIGH",
            seen=True,
        )
    )
    s.add(
        PerspectiveEvent(
            perspective_id="perspective-downgrade",
            server_id="server-downgrade",
            change_type="DOWNGRADE",
            old_tier="HIGH",
            new_tier="LOW",
            seen=True,
        )
    )
    s.add(
        PerspectiveEvent(
            perspective_id="perspective-upgrade",
            server_id="server-unseen",
            change_type="UNKNOWN",
            old_tier=None,
            new_tier=None,
            seen=False,
        )
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/perspectives/events/transitions")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_events"] == 3, body
    assert len(body["perspectives"]) == 2, body
    assert sum(item["unseen"] for item in body["perspectives"]) == 1, body

    upgrade_counts = [
        transition["count"]
        for perspective in body["perspectives"]
        for transition in perspective["transitions"]
        if transition["old_tier"] == "LOW" and transition["new_tier"] == "HIGH"
    ]
    assert upgrade_counts == [1], body
    assert sum(item["count"] for item in body["change_types"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)