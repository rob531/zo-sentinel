"""Acceptance self-test for the perspective events change-type API."""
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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            PerspectiveEvent(
                id=1,
                perspective_id="perspective-1",
                server_id="server-1",
                change_type="tier_changed",
                old_tier="LOW",
                new_tier="MEDIUM",
            ),
            PerspectiveEvent(
                id=2,
                perspective_id="perspective-1",
                server_id="server-2",
                change_type="tier_changed",
                old_tier="LOW",
                new_tier="MEDIUM",
            ),
            PerspectiveEvent(
                id=3,
                perspective_id="perspective-1",
                server_id="server-3",
                change_type="new_server",
                old_tier="NONE",
                new_tier="LOW",
            ),
            PerspectiveEvent(
                id=4,
                perspective_id="perspective-1",
                server_id="server-4",
                change_type="server_removed",
                old_tier="MEDIUM",
                new_tier="NONE",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/perspectives/events/change-types")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 4, body
    by_change_type = body["by_change_type"]
    assert by_change_type[0]["change_type"] == "tier_changed", body
    assert by_change_type[0]["count"] == 2, body
    assert by_change_type[0]["transitions"] == [
        {"old_tier": "LOW", "new_tier": "MEDIUM", "count": 2}
    ], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)