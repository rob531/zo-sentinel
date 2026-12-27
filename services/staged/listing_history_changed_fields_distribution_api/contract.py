from __future__ import annotations

import sys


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

    s = TestingSession()
    s.add(
        McpListingHistory(
            id=1,
            server_id="srv1",
            listing_sha256="sha1",
            name="A",
            registry_source="registry",
            url="https://example.test/a",
            description="A",
            changed_fields="name,description",
            lane="default",
        )
    )
    s.add(
        McpListingHistory(
            id=2,
            server_id="srv2",
            listing_sha256="sha2",
            name="B",
            registry_source="registry",
            url="https://example.test/b",
            description="B",
            changed_fields="name,description",
            lane="default",
        )
    )
    s.add(
        McpListingHistory(
            id=3,
            server_id="srv3",
            listing_sha256="sha3",
            name="C",
            registry_source="registry",
            url="https://example.test/c",
            description="C",
            changed_fields="url",
            lane="default",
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

    c = TestClient(app)
    r = c.get("/api/listing-history/changed-fields")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 3, body

    buckets = {bucket["changed_fields"]: bucket for bucket in body["buckets"]}
    assert buckets["name,description"]["rows"] == 2, body
    assert buckets["name,description"]["distinct_servers"] == 2, body
    assert buckets["url"]["rows"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)