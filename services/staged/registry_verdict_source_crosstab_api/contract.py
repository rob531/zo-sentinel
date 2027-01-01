"""Acceptance self-test for registry_verdict_source_crosstab_api."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.db import Base
    from app.models import McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    assessed_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    s = TestingSession()
    s.add(
        McpServerRegistry(
            server_id="srv1",
            name="Server One",
            registry_source="source-a",
            verdict="SAFE",
            risk_tier="HIGH",
            trust_score=95.0,
            confidence=0.98,
            last_assessed=assessed_at,
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv2",
            name="Server Two",
            registry_source="source-a",
            verdict="SAFE",
            risk_tier="HIGH",
            trust_score=90.0,
            confidence=0.95,
            last_assessed=assessed_at,
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv3",
            name="Server Three",
            registry_source="source-b",
            verdict="REVIEW",
            risk_tier="LOW",
            trust_score=75.0,
            confidence=0.85,
            last_assessed=assessed_at,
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
    r = c.get("/api/registry/verdict-source-crosstab")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_servers"] == 3, body
    assert len(body["by_source"]) == 2, body

    source = next(
        item for item in body["by_source"] if item["registry_source"] == "source-a"
    )
    assert any(item["verdict"] == "SAFE" for item in source["verdicts"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)