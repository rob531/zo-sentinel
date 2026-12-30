"""Contract self-test for the freshness surface ageing API."""
from __future__ import annotations

import sys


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
            surface="alpha",
            payload={"item": 1, "other": 2},
            compute_seconds=1.25,
        )
    )
    session.add(
        FreshnessStat(
            surface="beta",
            payload=[1, 2, 3],
            compute_seconds=2.5,
        )
    )
    session.add(
        FreshnessStat(
            surface="gamma",
            payload={"item": 1},
            compute_seconds=3.75,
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
    response = client.get("/api/freshness/surface-ageing")
    assert response.status_code == 200, response.text

    body = response.json()
    surfaces = body["surfaces"]
    assert len(surfaces) == 3, body
    alpha = next(item for item in surfaces if item["surface"] == "alpha")
    assert alpha["payload_size"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)