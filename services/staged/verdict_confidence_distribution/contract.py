"""Acceptance self-test for the verdict confidence distribution service."""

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
                server_id="srv-1",
                name="Trusted server 1",
                verdict="TRUSTED_GENERAL",
                confidence=0.10,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-2",
                name="Isolated server 1",
                verdict="HIGH_RISK_ISOLATED",
                confidence=0.30,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-3",
                name="Trusted server 2",
                verdict="TRUSTED_GENERAL",
                confidence=0.60,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-4",
                name="Isolated server 2",
                verdict="HIGH_RISK_ISOLATED",
                confidence=0.90,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-5",
                name="Unknown confidence 1",
                verdict="TRUSTED_GENERAL",
                confidence=None,
                risk_tier="UNKNOWN",
            ),
            McpServerRegistry(
                server_id="srv-6",
                name="Unknown confidence 2",
                verdict="HIGH_RISK_ISOLATED",
                confidence=None,
                risk_tier="UNKNOWN",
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
    response = client.get("/api/verdict/confidence")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 6, body
    bands = body["bands"]
    assert sum(band["count"] for band in bands) == body["total"], body
    assert body["missing_confidence"] == 2, body

    known_bands = [
        band
        for band in bands
        if str(band["band"]).lower() != "missing"
    ]
    assert len(known_bands) == 4, body
    assert all(band["count"] == 1 for band in known_bands), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)