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
    from app.models import Base, PerspectiveEvent

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    base = (
        datetime.now(timezone.utc)
        .replace(minute=0, second=0, microsecond=0)
        - timedelta(days=1)
    )

    s = TestingSession()
    s.add(
        PerspectiveEvent(
            perspective_id=1,
            server_id="srv1",
            change_type="tier_change",
            old_tier="LOW",
            new_tier="MEDIUM",
            created_at=base,
        )
    )
    s.add(
        PerspectiveEvent(
            perspective_id=1,
            server_id="srv2",
            change_type="tier_change",
            old_tier="LOW",
            new_tier="HIGH",
            created_at=base,
        )
    )
    s.add(
        PerspectiveEvent(
            perspective_id=1,
            server_id="srv3",
            change_type="tier_change",
            old_tier="MEDIUM",
            new_tier="HIGH",
            created_at=base + timedelta(hours=1),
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
    response = client.get("/api/perspectives/events/created-hourly")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body

    series = body["series"]
    assert len(series) == 2, body
    assert any(item["count"] == 2 for item in series), body
    assert any(item["count"] == 1 for item in series), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)