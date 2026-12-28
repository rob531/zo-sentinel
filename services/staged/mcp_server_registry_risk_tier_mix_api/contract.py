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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpServerRegistry(
            server_id="srv-critical-1",
            name="Critical Server One",
            risk_tier="CRITICAL",
            registry_source="official",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv-critical-2",
            name="Critical Server Two",
            risk_tier="CRITICAL",
            registry_source="community",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv-low-1",
            name="Low Server One",
            risk_tier="LOW",
            registry_source="official",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv-low-2",
            name="Low Server Two",
            risk_tier="LOW",
            registry_source="community",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv-unassayed-1",
            name="Unassayed Server",
            risk_tier=None,
            registry_source="community",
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
    response = client.get("/api/risk-tier/mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 5, body
    assert body["null_count"] == 1, body
    assert body.get("unassessed_note"), body

    buckets = (
        body.get("buckets")
        or body.get("tiers")
        or body.get("distribution")
        or body.get("risk_tier_distribution")
    )
    assert buckets is not None, body
    if isinstance(buckets, dict):
        buckets = list(buckets.values())

    critical = next(
        bucket
        for bucket in buckets
        if str(bucket.get("tier", "")).upper() == "CRITICAL"
    )
    assert critical["count"] == 2, body
    assert "pct" in critical, body
    assert "sample_server_ids" in critical, body
    assert len(critical["sample_server_ids"]) <= 5, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)