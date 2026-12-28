"""Acceptance self-test for the MCP server registry scan-count histogram API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-never",
                name="Never scanned",
                registry_source="registry-a",
                scan_count=0,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-once",
                name="Once scanned",
                registry_source="registry-a",
                scan_count=1,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-low",
                name="Low scans",
                registry_source="registry-b",
                scan_count=3,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-mid",
                name="Mid scans",
                registry_source="registry-b",
                scan_count=10,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-high",
                name="High scans",
                registry_source="registry-c",
                scan_count=40,
                risk_tier="HIGH",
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
    response = client.get("/api/registry/scan-count-histogram")
    assert response.status_code == 200, response.text

    body = response.json()
    bands = {item["band"]: item["count"] for item in body["bands"]}
    assert body["total_servers"] == 5, body
    assert bands["never_scanned"] == 1, body
    assert bands["high_21plus"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)