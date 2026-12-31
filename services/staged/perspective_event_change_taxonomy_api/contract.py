"""contract.py -- acceptance self-test for perspective_event_change_taxonomy_api.

Run:  python -m services.staged.perspective_event_change_taxonomy_api.contract
Prints PASS and exits 0 on success; FAIL and exits 1 otherwise.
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
    s.add_all([
        PerspectiveEvent(
            perspective_id="p1",
            server_id="s1",
            change_type="ESCALATED",
            old_tier="LOW",
            new_tier="MEDIUM",
            seen=False,
        ),
        PerspectiveEvent(
            perspective_id="p1",
            server_id="s2",
            change_type="ESCALATED",
            old_tier="LOW",
            new_tier="MEDIUM",
            seen=True,
        ),
        PerspectiveEvent(
            perspective_id="p2",
            server_id="s3",
            change_type="DEESCALATED",
            old_tier="HIGH",
            new_tier="MEDIUM",
            seen=False,
        ),
        PerspectiveEvent(
            perspective_id="p3",
            server_id="s4",
            change_type="DEESCALATED",
            old_tier="MEDIUM",
            new_tier="LOW",
            seen=False,
        ),
    ])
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

    c = TestClient(app)
    r = c.get("/api/perspectives/event-taxonomy")
    assert r.status_code == 200, r.text
    body = r.json()

    transitions = {
        (row["old_tier"], row["new_tier"]): row["count"]
        for row in body["transitions"]
    }
    assert transitions.get(("LOW", "MEDIUM")) == 2, body
    assert transitions.get(("HIGH", "MEDIUM")) == 1, body
    assert transitions.get(("MEDIUM", "LOW")) == 1, body
    assert body["unseen"] == 3, body
    assert body["total_events"] == 4, body
    assert body["perspectives"] == 3, body

    change_types = {row["change_type"]: row["count"] for row in body["change_types"]}
    assert change_types.get("ESCALATED") == 2, body
    assert change_types.get("DEESCALATED") == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)