"""Acceptance self-test for the listing change field taxonomy API."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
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

    observed_at = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="srv1",
                listing_sha256="sha1",
                name="A",
                registry_source="registry",
                url="https://example.test/1",
                description="first",
                changed_fields="description,url",
                lane="compute",
                observed_at=observed_at,
            ),
            McpListingHistory(
                id=2,
                server_id="srv2",
                listing_sha256="sha2",
                name="B",
                registry_source="registry",
                url="https://example.test/2",
                description="second",
                changed_fields="description,url",
                lane="compute",
                observed_at=observed_at,
            ),
            McpListingHistory(
                id=3,
                server_id="srv3",
                listing_sha256="sha3",
                name="C",
                registry_source="registry",
                url="https://example.test/3",
                description="third",
                changed_fields="name",
                lane="data",
                observed_at=observed_at,
            ),
            McpListingHistory(
                id=4,
                server_id="srv4",
                listing_sha256="sha4",
                name="D",
                registry_source="registry",
                url="https://example.test/4",
                description="fourth",
                changed_fields="",
                lane="data",
                observed_at=observed_at,
            ),
            McpListingHistory(
                id=5,
                server_id="srv5",
                listing_sha256="sha5",
                name="E",
                registry_source="registry",
                url="https://example.test/5",
                description="fifth",
                changed_fields=None,
                lane="tools",
                observed_at=observed_at,
            ),
        ]
    )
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
    response = client.get(
        "/api/registry/listing-change-taxonomy", params={"days": 30}
    )
    assert response.status_code == 200, response.text
    body = response.json()

    fields = {item["field"]: item["count"] for item in body["by_field"]}
    assert fields.get("description") == 2, body
    assert fields.get("url") == 2, body
    assert body["total_changes"] == 3, body
    assert body["servers_changed"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)