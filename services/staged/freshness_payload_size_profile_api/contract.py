"""Acceptance self-test for the freshness payload-size profile API."""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, FreshnessStat

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(
        FreshnessStat(
            surface="small-surface",
            payload={"items": ["small"]},
            computed_at=datetime(2024, 1, 1, 0, 0, 0),
        )
    )
    session.add(
        FreshnessStat(
            surface="large-surface",
            payload={"items": ["large" * 1000]},
            computed_at=datetime(2024, 1, 2, 0, 0, 0),
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/freshness/payload-size-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["surface_count"] == 2, body
    assert body["largest_surface"] == "large-surface", body

    surfaces = {item["surface"]: item for item in body["surfaces"]}
    assert set(surfaces) == {"small-surface", "large-surface"}, body
    for item in surfaces.values():
        assert isinstance(item["rows"], int) and item["rows"] > 0, body
        assert isinstance(item["avg_bytes"], int) and item["avg_bytes"] > 0, body
        assert isinstance(item["max_bytes"], int) and item["max_bytes"] > 0, body
        assert isinstance(item["last_computed_at"], str), body

    assert (
        surfaces["large-surface"]["max_bytes"]
        > surfaces["small-surface"]["max_bytes"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)