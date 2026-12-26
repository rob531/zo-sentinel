"""Contract self-test for the vuln-links linked-at-hourly API."""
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
    from app.models import Base, VulnLink

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        VulnLink(
            advisory_id="adv-1",
            linked_at=datetime(2025, 1, 1, 3, 15),
            match_basis="exact",
            match_confidence=0.9,
            match_value="example-1",
            server_id="srv-1",
        )
    )
    s.add(
        VulnLink(
            advisory_id="adv-2",
            linked_at=datetime(2025, 1, 2, 17, 45),
            match_basis="exact",
            match_confidence=0.8,
            match_value="example-2",
            server_id="srv-2",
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
    response = client.get("/api/vuln-links/linked-at-hourly")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["source"] == "vuln_links", body
    assert body["total"] == 2, body
    assert body["distinct_advisories"] == 2, body

    hourly = {item["hour"]: item["count"] for item in body["hourly"]}
    assert hourly.get(3) == 1, body
    assert hourly.get(17) == 1, body
    assert all(0 <= hour <= 23 for hour in hourly), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)