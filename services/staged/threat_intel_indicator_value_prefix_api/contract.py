from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, ThreatIntelRef

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="alpha:one",
                pulse_id="pulse-1",
                source="test",
                source_url="https://example.test/1",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="alpha:two",
                pulse_id="pulse-1",
                source="test",
                source_url="https://example.test/2",
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="alpha/three",
                pulse_id="pulse-1",
                source="test",
                source_url="https://example.test/3",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="beta:one",
                pulse_id="pulse-1",
                source="test",
                source_url="https://example.test/4",
            ),
        ]
    )
    session.commit()
    session.close()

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
    response = client.get("/api/threat-intel/indicator-value-prefix")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 4, body
    assert body["prefixes"][0]["count"] == 3, body

    limited = client.get(
        "/api/threat-intel/indicator-value-prefix",
        params={"limit": 1},
    )
    assert limited.status_code == 200, limited.text
    limited_body = limited.json()
    assert limited_body["total"] == 4, limited_body
    assert len(limited_body["prefixes"]) == 1, limited_body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)