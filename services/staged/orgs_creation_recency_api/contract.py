"""Acceptance self-test for the org creation recency API."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, Org

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow().replace(microsecond=0)
    session = TestingSession()
    session.add(Org(id=1, name="today", created_at=now))
    session.add(Org(id=2, name="ten-days-ago", created_at=now - timedelta(days=10)))
    session.add(Org(id=3, name="two-hundred-days-ago", created_at=now - timedelta(days=200)))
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
    response = client.get("/api/orgs/creation-recency")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_orgs"] == 3, body
    assert body["windows"]["d7"] == 1, body
    assert body["windows"]["d30"] == 2, body
    assert body["windows"]["d90"] == 2, body
    assert isinstance(body["series"], list), body
    assert len(body["series"]) == 30, body
    assert all(
        isinstance(item, dict)
        and isinstance(item.get("date"), str)
        and isinstance(item.get("count"), int)
        for item in body["series"]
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