"""Acceptance self-test for the freshness surface compute-time service."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    session = testing_session()
    session.add(
        FreshnessStat(
            surface="registry_scan",
            payload={"a": 1},
            compute_seconds=1.5,
            computed_at=datetime.now(timezone.utc),
        )
    )
    session.add(
        FreshnessStat(
            surface="advisory_fetch",
            payload={"b": 2, "c": 3},
            compute_seconds=0.25,
            computed_at=datetime.now(timezone.utc),
        )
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
    response = client.get("/api/freshness/surface-compute-times")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["surfaces"]) == 2, body
    assert body["surfaces"][0]["surface"] == "registry_scan", body
    assert body["surfaces"][0]["compute_seconds"] == 1.5, body
    assert body["surfaces"][0]["payload_keys"] == ["a"], body
    assert body["surfaces"][0]["payload_bytes"] > 0, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)