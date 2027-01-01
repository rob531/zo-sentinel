"""Acceptance self-test for the perspective snapshot size profile API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, Perspective, PerspectiveSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now()
    session = TestingSession()
    session.add(
        Perspective(
            id="perspective-a",
            name="Perspective A",
            created_by="contract-test",
            facet_filters=[],
        )
    )
    session.add(
        Perspective(
            id="perspective-b",
            name="Perspective B",
            created_by="contract-test",
            facet_filters=[],
        )
    )
    session.add(
        PerspectiveSnapshot(
            id=1,
            perspective_id="perspective-a",
            taken_at=now - timedelta(days=2),
            membership=["server-1", "server-2"],
        )
    )
    session.add(
        PerspectiveSnapshot(
            id=2,
            perspective_id="perspective-a",
            taken_at=now,
            membership=["server-1", "server-2", "server-3"],
        )
    )
    session.add(
        PerspectiveSnapshot(
            id=3,
            perspective_id="perspective-b",
            taken_at=now,
            membership=[],
        )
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
    response = client.get("/api/perspectives/snapshot-size-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert "perspectives" in body, body
    assert len(body["perspectives"]) == 2, body

    first = body["perspectives"][0]
    second = body["perspectives"][1]
    assert first["perspective_id"] == "perspective-a", body
    assert first["snapshots"] == 2, body
    assert first["avg_members"] == (2 + 3) / 2, body
    assert first["latest_members"] == 3, body
    assert first["min_members"] == 2, body
    assert first["max_members"] == 3, body

    assert second["perspective_id"] == "perspective-b", body
    assert second["snapshots"] == 1, body
    assert second["avg_members"] == 0, body
    assert second["min_members"] == 0, body
    assert second["max_members"] == 0, body
    assert second["latest_members"] == 0, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)