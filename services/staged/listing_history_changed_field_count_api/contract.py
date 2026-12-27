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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(
        McpListingHistory(
            server_id="srv1",
            listing_sha256="listing-1",
            changed_fields="",
        )
    )
    session.add(
        McpListingHistory(
            server_id="srv1",
            listing_sha256="listing-2",
            changed_fields="url",
        )
    )
    session.add(
        McpListingHistory(
            server_id="srv2",
            listing_sha256="listing-3",
            changed_fields="url,description",
        )
    )
    session.add(
        McpListingHistory(
            server_id="srv3",
            listing_sha256="listing-4",
            changed_fields="name,url,description,lane",
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/listing-history/changed-field-count")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bands"], body
    assert body["total_listings"] == 4, body
    assert next(
        band for band in body["bands"] if band["band"] == "4+"
    )["listing_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)