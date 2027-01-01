"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services._exemplar.contract   ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="LOW"))
    s.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="LOW"))
    s.add(McpServerRegistry(server_id="srv3", name="C", risk_tier="HIGH"))
    s.add(McpServerRegistry(server_id="srv4", name="D", risk_tier="HIGH"))
    s.add(
        McpHandshakeReading(
            id=1,
            source="alpha",
            server_id="srv1",
            init_status=200,
            tools_status=200,
            tool_count=0,
            observed_at=now,
            read_date=now,
        )
    )
    s.add(
        McpHandshakeReading(
            id=2,
            source="alpha",
            server_id="srv2",
            init_status=200,
            tools_status=404,
            tool_count=2,
            observed_at=now - timedelta(minutes=1),
            read_date=now,
        )
    )
    s.add(
        McpHandshakeReading(
            id=3,
            source="beta",
            server_id="srv3",
            init_status=500,
            tools_status=200,
            tool_count=4,
            observed_at=now - timedelta(minutes=2),
            read_date=now,
        )
    )
    s.add(
        McpHandshakeReading(
            id=4,
            source="gamma",
            server_id="srv4",
            init_status=0,
            tools_status=0,
            tool_count=6,
            observed_at=now - timedelta(minutes=3),
            read_date=now,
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
    response = client.get("/api/handshake/health")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["days"] == 30, body
    assert len(body["sources"]) == 3, body

    sources = {item["source"]: item for item in body["sources"]}
    assert set(sources) == {"alpha", "beta", "gamma"}, body
    assert sources["alpha"]["observations"] == 2, body
    assert sources["alpha"]["init_ok"] == 2, body
    assert sources["alpha"]["tools_ok"] == 1, body
    assert sources["alpha"]["init_failed"] == 0, body
    assert sources["alpha"]["tool_count_zero"] == 1, body
    assert sources["alpha"]["avg_tool_count"] == 1.0, body
    assert sources["alpha"]["risk_tiers"] == {"LOW": 2, "MEDIUM": 0, "HIGH": 0}, body

    assert sources["beta"]["observations"] == 1, body
    assert sources["beta"]["init_ok"] == 0, body
    assert sources["beta"]["tools_ok"] == 1, body
    assert sources["beta"]["init_failed"] == 1, body
    assert sources["beta"]["tool_count_zero"] == 0, body
    assert sources["beta"]["avg_tool_count"] == 4.0, body
    assert sources["beta"]["risk_tiers"] == {"LOW": 0, "MEDIUM": 0, "HIGH": 1}, body

    assert sources["gamma"]["observations"] == 1, body
    assert sources["gamma"]["init_ok"] == 0, body
    assert sources["gamma"]["tools_ok"] == 0, body
    assert sources["gamma"]["init_failed"] == 0, body
    assert sources["gamma"]["tool_count_zero"] == 0, body
    assert sources["gamma"]["avg_tool_count"] == 6.0, body
    assert sources["gamma"]["risk_tiers"] == {"LOW": 0, "MEDIUM": 0, "HIGH": 1}, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)