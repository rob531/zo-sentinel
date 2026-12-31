"""Acceptance self-test for listing_sha256_duplicate_rate_api."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpListingHistory(
                server_id="srv-alpha-1",
                listing_sha256="shared-sha256",
                name="Alpha listing",
                registry_source="alpha",
                url="https://alpha.example/one",
                lane="stable",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv-alpha-2",
                listing_sha256="shared-sha256",
                name="Alpha listing",
                registry_source="alpha",
                url="https://alpha.example/two",
                lane="stable",
                observed_at=now,
            ),
            McpListingHistory(
                server_id="srv-beta-1",
                listing_sha256="unique-sha256",
                name="Beta listing",
                registry_source="beta",
                url="https://beta.example/one",
                lane="stable",
                observed_at=now,
            ),
        ]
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
    response = client.get(
        "/api/registry/listing-sha256-duplication",
        params={"days": 3650},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 3650, body
    assert isinstance(body["by_source"], list), body

    sources = {item["registry_source"]: item for item in body["by_source"]}
    assert sources["alpha"]["listings"] == 2, body
    assert sources["alpha"]["distinct_sha256"] == 1, body
    assert sources["alpha"]["duplicated_sha256"] == 1, body
    assert sources["alpha"]["duplicate_rate"] == 1.0, body

    assert sources["beta"]["listings"] == 1, body
    assert sources["beta"]["distinct_sha256"] == 1, body
    assert sources["beta"]["duplicated_sha256"] == 0, body
    assert sources["beta"]["duplicate_rate"] == 0.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)