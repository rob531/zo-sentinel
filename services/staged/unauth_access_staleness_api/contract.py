"""Acceptance self-test for the unauth access staleness API."""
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
    from app.models import Base, McpUnauthAccess

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    seeded_flags = [True, False, True, False, True]
    offsets = [0, 3, 10, 45, 200]
    server_ids = ["stale-srv-1", "stale-srv-2", "stale-srv-3", "stale-srv-4", "stale-srv-5"]

    session = testing_session()
    try:
        for index, (server_id, offset, flag) in enumerate(
            zip(server_ids, offsets, seeded_flags), start=1
        ):
            session.add(
                McpUnauthAccess(
                    server_id=server_id,
                    source=f"contract-{index}",
                    unauth_access=flag,
                    updated_at=now - timedelta(days=offset),
                    url=f"https://example.test/{index}",
                )
            )
        session.commit()
    finally:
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
    response = client.get("/api/unauth-access/staleness")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 5, body
    bands = body["bands"]
    assert sum(item["count"] for item in bands) == body["total"] == 5, body

    band_counts = {item["band"]: item["count"] for item in bands}
    assert band_counts.get("0-1d") == 1, body
    assert set(band_counts) == {"0-1d", "1-7d", "7-30d", "30-90d", "90d+"}, body

    flags = body["flags"]
    returned_flags = {item["unauth_access"] for item in flags}
    assert returned_flags == set(seeded_flags), body
    assert sum(item["count"] for item in flags) == 5, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)