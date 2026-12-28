from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Perspective, PerspectiveSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Perspective.__table__.create(engine)
    PerspectiveSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    seed_session = TestingSession()
    seed_session.add(
        Perspective(
            id="perspective-growing",
            name="Growing perspective",
            description="Perspective with membership snapshots",
            facet_filters={},
            created_by="acceptance-user",
        )
    )
    seed_session.add(
        Perspective(
            id="perspective-empty",
            name="Empty perspective",
            description="Perspective without membership snapshots",
            facet_filters={},
            created_by="acceptance-user",
        )
    )

    started_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    seed_session.add(
        PerspectiveSnapshot(
            id=1,
            perspective_id="perspective-growing",
            taken_at=started_at,
            membership=["server-1"],
        )
    )
    seed_session.add(
        PerspectiveSnapshot(
            id=2,
            perspective_id="perspective-growing",
            taken_at=started_at + timedelta(days=1),
            membership=["server-1", "server-2", "server-3"],
        )
    )
    seed_session.add(
        PerspectiveSnapshot(
            id=3,
            perspective_id="perspective-growing",
            taken_at=started_at + timedelta(days=2),
            membership=["server-1", "server-2"],
        )
    )
    seed_session.commit()
    seed_session.close()

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(test_app)
    response = client.get("/api/perspectives/membership-growth")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == {"perspectives", "generated_at"}, body
    assert len(body["perspectives"]) == 2, body

    growing = next(
        item
        for item in body["perspectives"]
        if item["perspective_id"] == "perspective-growing"
    )
    assert [snapshot["member_count"] for snapshot in growing["snapshots"]] == [
        1,
        3,
        2,
    ], growing
    assert [snapshot["taken_at"] for snapshot in growing["snapshots"]] == sorted(
        snapshot["taken_at"] for snapshot in growing["snapshots"]
    ), growing
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)