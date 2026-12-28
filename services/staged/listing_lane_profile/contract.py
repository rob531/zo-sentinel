"""Acceptance self-test for the listing lane profile service."""

from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpListingHistory

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine, checkfirst=True)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                server_id="server-a",
                listing_sha256="listing-a-1",
                name="Listing A1",
                registry_source="npm",
                url="https://registry.example/a1",
                description="First discovery listing",
                changed_fields="tools",
                lane="discovery",
            ),
            McpListingHistory(
                server_id="server-a",
                listing_sha256="listing-a-2",
                name="Listing A2",
                registry_source="npm",
                url="https://registry.example/a2",
                description="Updated discovery listing",
                changed_fields="tools",
                lane="discovery",
            ),
            McpListingHistory(
                server_id="server-b",
                listing_sha256="listing-b-1",
                name="Listing B1",
                registry_source="npm",
                url="https://registry.example/b1",
                description="Another discovery listing",
                changed_fields="schema",
                lane="discovery",
            ),
            McpListingHistory(
                server_id="server-b",
                listing_sha256="listing-b-2",
                name="Listing B2",
                registry_source="pypi",
                url="https://registry.example/b2",
                description="Security listing",
                changed_fields="auth",
                lane="security",
            ),
            McpListingHistory(
                server_id="server-c",
                listing_sha256="listing-c-1",
                name="Listing C1",
                registry_source="pypi",
                url="https://registry.example/c1",
                description="Updated security listing",
                changed_fields="auth",
                lane="security",
            ),
        ]
    )
    session.commit()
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
    response = client.get("/api/registry/listing-lanes")
    assert response.status_code == 200, response.text

    body = response.json()
    lanes = body["lanes"]
    assert body["total_rows"] == 5, body
    assert sum(lane["row_count"] for lane in lanes) == 5, body
    assert len(lanes) >= 2, body
    assert max(lane["row_count"] for lane in lanes) == 3, body
    assert lanes[0]["row_count"] == 3, body
    assert len(body["registry_sources"]) == 2, body
    assert sum(source["row_count"] for source in body["registry_sources"]) == 5, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)