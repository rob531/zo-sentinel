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
    from app.models import Base, McpListingHistory

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add_all(
        [
            McpListingHistory(
                server_id="srv1",
                listing_sha256="sha1",
                name="Server 1",
                registry_source="github",
                changed_fields="[]",
                lane="fast",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv2",
                listing_sha256="sha2",
                name="Server 2",
                registry_source="github",
                changed_fields="[]",
                lane="fast",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv3",
                listing_sha256="sha3",
                name="Server 3",
                registry_source="github",
                changed_fields="[]",
                lane="slow",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv4",
                listing_sha256="sha4",
                name="Server 4",
                registry_source="gitlab",
                changed_fields="[]",
                lane="fast",
                observed_at=now,
            ),
        ]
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
    response = client.get("/api/registry/listing-history/source-lane-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_pairs"] == 3, body

    pairs = body["pairs"]
    github_fast = next(
        (
            pair
            for pair in pairs
            if pair["registry_source"] == "github" and pair["lane"] == "fast"
        ),
        None,
    )
    assert github_fast is not None, body
    assert github_fast["server_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)