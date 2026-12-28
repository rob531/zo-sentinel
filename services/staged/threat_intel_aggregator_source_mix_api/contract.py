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

    s = TestingSession()
    s.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.1",
            pulse_id="pulse-1",
            source="aggregator-alpha",
            source_url="https://example.test/aggregator/1",
            is_aggregator=True,
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="domain",
            indicator_value="direct.example",
            pulse_id="pulse-2",
            source="direct-beta",
            source_url="https://example.test/direct/1",
            is_aggregator=False,
        )
    )
    s.add(
        ThreatIntelRef(
            indicator_type="ip",
            indicator_value="192.0.2.2",
            pulse_id="pulse-3",
            source="direct-beta",
            source_url="https://example.test/direct/2",
            is_aggregator=False,
        )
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

    c = TestClient(app)
    r = c.get("/api/threat-intel/source-mix")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3, body
    assert body["aggregator_count"] == 1, body
    assert body["direct_count"] == 2, body
    assert len(body["by_source"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)