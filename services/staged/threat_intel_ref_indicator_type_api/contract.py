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
    rows = [
        ("ip", "ip-1", "pulse-1", "https://example.test/1", False),
        ("ip", "ip-2", "pulse-2", "https://example.test/2", True),
        ("domain", "domain-1", "pulse-3", "https://example.test/3", False),
        ("domain", "domain-2", "pulse-4", "https://example.test/4", False),
        ("url", "url-1", "pulse-5", "https://example.test/5", False),
        ("url", "url-2", "pulse-6", "https://example.test/6", False),
    ]
    for indicator_type, indicator_value, pulse_id, source_url, is_aggregator in rows:
        s.add(
            ThreatIntelRef(
                indicator_type=indicator_type,
                indicator_value=indicator_value,
                pulse_id=pulse_id,
                source="contract-test",
                source_url=source_url,
                is_aggregator=is_aggregator,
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

    client = TestClient(app)
    response = client.get("/api/threat-intel/indicator-types")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 6, body
    assert len(body["types"]) == 3, body
    assert any(item["count"] == 2 for item in body["types"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)