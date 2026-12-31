"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpListingHistory

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    observed_at = datetime.utcnow() - timedelta(days=1)
    s = TestingSession()
    s.add(
        McpListingHistory(
            listing_sha256="sha-1",
            server_id="srv1",
            name="A",
            changed_fields="description,url",
            lane="alpha",
            observed_at=observed_at,
        )
    )
    s.add(
        McpListingHistory(
            listing_sha256="sha-2",
            server_id="srv2",
            name="B",
            changed_fields="name",
            lane="alpha",
            observed_at=observed_at,
        )
    )
    s.add(
        McpListingHistory(
            listing_sha256="sha-3",
            server_id="srv3",
            name="C",
            changed_fields=None,
            lane="alpha",
            observed_at=observed_at,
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
    response = client.get("/api/listing/changed-fields-mix")
    assert response.status_code == 200, response.text
    body = response.json()

    tokens = {item["token"]: item["count"] for item in body["tokens"]}
    assert tokens.get("description") == 1, body
    assert tokens.get("url") == 1, body
    assert body["unchanged"] == 1, body
    assert body["total_rows"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)