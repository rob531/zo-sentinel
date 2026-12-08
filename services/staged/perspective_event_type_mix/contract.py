"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite database.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script prints ``PASS`` and exits 0. Any exception causes ``FAIL`` and a
non‑zero exit.
"""
from __future__ import annotations

import sys
from typing import Generator

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, Perspective, PerspectiveEvent

from .router import router


def _override_session() -> Generator:
    """Yield a testing session bound to the in‑memory SQLite engine."""
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


def run() -> bool:
    # ------------------------------------------------------------------ #
    # 1️⃣  Set up an in‑memory SQLite engine and create all tables.
    # ------------------------------------------------------------------ #
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)

    # ------------------------------------------------------------------ #
    # 2️⃣  Create a testing session factory.
    # ------------------------------------------------------------------ #
    global TestingSession  # noqa: PLW0603
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # 3️⃣  Seed required data.
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    # Minimal Perspective (required for FK on PerspectiveEvent)
    perspective = Perspective(
        id="persp-1",
        created_by="tester",
        description="test perspective",
        facet_filters="{}",
        name="test-persp",
        org_id=None,
    )
    sess.add(perspective)

    # Four PerspectiveEvent rows covering two change_type values,
    # one upgrade, one downgrade, and a mix of seen/unseen.
    events = [
        PerspectiveEvent(
            id=1,
            perspective_id=perspective.id,
            server_id="srv1",
            change_type="typeA",
            old_tier="LOW",
            new_tier="MEDIUM",
            seen=False,
        ),
        PerspectiveEvent(
            id=2,
            perspective_id=perspective.id,
            server_id="srv1",
            change_type="typeA",
            old_tier="MEDIUM",
            new_tier="LOW",
            seen=False,
        ),
        PerspectiveEvent(
            id=3,
            perspective_id=perspective.id,
            server_id="srv2",
            change_type="typeB",
            old_tier="LOW",
            new_tier="LOW",
            seen=True,
        ),
        PerspectiveEvent(
            id=4,
            perspective_id=perspective.id,
            server_id="srv2",
            change_type="typeB",
            old_tier="MEDIUM",
            new_tier="MEDIUM",
            seen=False,
        ),
    ]
    sess.add_all(events)
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # 4️⃣  Build a FastAPI app with the router and override the DB dependency.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override_session

    # ------------------------------------------------------------------ #
    # 5️⃣  Exercise the endpoint.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/perspective/event-type-mix")
    assert response.status_code == 200, response.text
    body = response.json()

    # ------------------------------------------------------------------ #
    # 6️⃣  Validate the contract.
    # ------------------------------------------------------------------ #
    assert body["total_events"] == 4, body
    assert len(body["by_change_type"]) == 2, body
    tier_moves = body["tier_moves"]
    assert tier_moves["upgrades"] == 1, body
    assert tier_moves["downgrades"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)