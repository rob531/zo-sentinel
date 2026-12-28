"""Acceptance self-test for the listing history top-names service."""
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-alpha-1",
                    listing_sha256="alpha-1",
                    name="alpha",
                ),
                McpListingHistory(
                    server_id="server-alpha-2",
                    listing_sha256="alpha-2",
                    name="alpha",
                ),
                McpListingHistory(
                    server_id="server-alpha-3",
                    listing_sha256="alpha-3",
                    name="alpha",
                ),
                McpListingHistory(
                    server_id="server-beta-1",
                    listing_sha256="beta-1",
                    name="beta",
                ),
                McpListingHistory(
                    server_id="server-gamma-1",
                    listing_sha256="gamma-1",
                    name="gamma",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/listing-history/top-names")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["names"]) == 3, body
    assert body["total_names"] == 3, body

    by_name = {item["name"]: item for item in body["names"]}
    assert by_name["alpha"]["observations"] == 3, body
    assert by_name["alpha"]["servers"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)