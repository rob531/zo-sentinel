"""Acceptance self-test for the server confidence-band histogram service."""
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
                server_id="confidence-1",
                name="Confidence 1",
                verdict="MALICIOUS",
                risk_tier="HIGH",
                confidence=0.1,
            ),
            McpServerRegistry(
                server_id="confidence-2",
                name="Confidence 2",
                verdict="SUSPICIOUS",
                risk_tier="HIGH",
                confidence=0.35,
            ),
            McpServerRegistry(
                server_id="confidence-3",
                name="Confidence 3",
                verdict="SAFE",
                risk_tier="LOW",
                confidence=0.55,
            ),
            McpServerRegistry(
                server_id="confidence-4",
                name="Confidence 4",
                verdict="SAFE",
                risk_tier="LOW",
                confidence=0.9,
            ),
            McpServerRegistry(
                server_id="confidence-5",
                name="Confidence 5",
                verdict="UNKNOWN",
                risk_tier="MEDIUM",
                confidence=None,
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
    response = client.get("/api/servers/confidence-bands")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_scored"] == 4, body
    assert body["unscored"] == 1, body

    bands = body["bands"]
    assert sum(band["count"] for band in bands) == 4, body
    counts = {band["band"]: band["count"] for band in bands}
    assert counts["0.0-0.2"] == 1, body
    assert counts["0.2-0.4"] == 1, body
    assert counts["0.4-0.6"] == 1, body
    assert counts["0.6-0.8"] == 0, body
    assert counts["0.8-1.0"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)