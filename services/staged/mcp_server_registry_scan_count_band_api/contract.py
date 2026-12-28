"""Acceptance self-test for the MCP server registry scan-count band service."""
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="scan-band-0",
                name="Scan Band 0",
                registry_source="test",
                risk_tier="LOW",
                scan_count=0,
            ),
            McpServerRegistry(
                server_id="scan-band-2",
                name="Scan Band 2",
                registry_source="test",
                risk_tier="HIGH",
                scan_count=2,
            ),
            McpServerRegistry(
                server_id="scan-band-7",
                name="Scan Band 7",
                registry_source="test",
                risk_tier="MEDIUM",
                scan_count=7,
            ),
            McpServerRegistry(
                server_id="scan-band-100",
                name="Scan Band 100",
                registry_source="test",
                risk_tier="CRITICAL",
                scan_count=100,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/servers/scan-count-band")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 4, body

    bands = body["bands"]
    assert isinstance(bands, list), body
    assert all(isinstance(band.get("risk_tier_mix"), dict) for band in bands), body
    assert sum(band["server_count"] for band in bands) == 4, body

    band_50_plus = next(band for band in bands if band["band"] == "50+")
    assert band_50_plus["server_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)