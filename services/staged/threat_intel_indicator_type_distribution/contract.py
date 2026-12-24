from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, ThreatIntelRef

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
        session.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
        session.add(
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-ip-1",
                pulse_name="IP Pulse",
                is_aggregator=True,
                source="alpha",
                source_url="https://example.test/ip/1",
            )
        )
        session.add(
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-ip-2",
                pulse_name="IP Pulse 2",
                is_aggregator=False,
                source="beta",
                source_url="https://example.test/ip/2",
            )
        )
        session.add(
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-domain",
                pulse_name="Domain Pulse",
                is_aggregator=False,
                source="alpha",
                source_url="https://example.test/domain",
            )
        )
        session.add(
            ThreatIntelRef(
                indicator_type="hash",
                indicator_value="abc123",
                pulse_id="pulse-hash",
                pulse_name="Hash Pulse",
                is_aggregator=False,
                source="gamma",
                source_url="https://example.test/hash",
            )
        )
        session.commit()
    finally:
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
    response = client.get("/api/threat-intel/indicator-types")
    assert response.status_code == 200, response.text
    body = response.json()

    entries = body["indicator_types"]
    assert len(entries) >= 3, body
    assert body["total_refs"] == 4, body

    by_type = {entry["indicator_type"]: entry for entry in entries}
    assert by_type["ip"]["ref_count"] > by_type["ip"]["distinct_indicators"], body
    assert by_type["ip"]["ref_count"] == 2, body
    assert by_type["ip"]["distinct_indicators"] == 1, body
    assert by_type["ip"]["aggregator_refs"] == 1, body
    assert by_type["ip"]["distinct_sources"] == 2, body
    assert body["total_types"] == 3, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)