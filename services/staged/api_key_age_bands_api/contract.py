from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import ApiKey, Base, Org

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    session = TestingSession()
    try:
        session.add(Org(id=42, name="Example Org"))
        session.add_all(
            [
                ApiKey(
                    id=101,
                    org_id=42,
                    key_hash="hash-recent",
                    label="recent",
                    created_at=now - timedelta(days=2),
                ),
                ApiKey(
                    id=102,
                    org_id=42,
                    key_hash="hash-medium",
                    label="medium",
                    created_at=now - timedelta(days=20),
                ),
                ApiKey(
                    id=103,
                    org_id=42,
                    key_hash="hash-old",
                    label="old",
                    created_at=now - timedelta(days=60),
                ),
                ApiKey(
                    id=104,
                    org_id=42,
                    key_hash="hash-oldest",
                    label="oldest",
                    created_at=now - timedelta(days=120),
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/tenancy/api-key-age-bands", params={"org_id": 42})
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_keys"] == 4, body
    assert len(body["bands"]) == 6, body

    recent = next(item for item in body["bands"] if item["band"] == "0-7")
    assert recent["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)