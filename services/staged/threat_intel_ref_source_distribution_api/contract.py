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
                indicator_type="ipv4",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Example pulse",
                source="otx",
                source_url="https://otx.example/1",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.org",
                pulse_id="pulse-2",
                pulse_name="Example pulse",
                source="otx",
                source_url="https://otx.example/2",
                is_aggregator=True,
            ),
            ThreatIntelRef(
                indicator_type="ipv4",
                indicator_value="192.0.2.2",
                pulse_id="pulse-3",
                pulse_name="Example pulse",
                source="misp",
                source_url="https://misp.example/1",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.net",
                pulse_id="pulse-3",
                pulse_name="Example pulse",
                source="misp",
                source_url="https://misp.example/2",
                is_aggregator=False,
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://example.com/path",
                pulse_id="pulse-4",
                pulse_name="Example pulse",
                source="urlscan",
                source_url="https://urlscan.example/1",
                is_aggregator=False,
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
    response = client.get("/api/threat-intel/refs/source-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["sources"]) == 3, body

    by_source = {item["source"]: item for item in body["sources"]}
    assert by_source["otx"]["ref_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)