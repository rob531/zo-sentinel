"""Contract self-test for the freshness_compute_seconds_profile_api service."""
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(FreshnessStat(surface="surface_a", payload={}, compute_seconds=0.5))
    session.add(FreshnessStat(surface="surface_b", payload={}, compute_seconds=9.0))
    session.add(FreshnessStat(surface="surface_c", payload={}, compute_seconds=1.0))
    session.commit()
    session.close()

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
    response = client.get("/api/freshness/compute-seconds")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["surfaces"]) == 3, body
    assert body["slowest_surface"] == "surface_b", body
    assert abs(body["avg_compute_seconds"] - (0.5 + 9.0 + 1.0) / 3.0) <= 0.01, body
    assert any(
        surface["surface"] == "surface_b"
        and surface["slow"] is True
        for surface in body["surfaces"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)