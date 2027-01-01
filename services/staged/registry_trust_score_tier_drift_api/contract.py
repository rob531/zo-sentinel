"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run: python -m services.staged.registry_trust_score_tier_drift_api.contract
"""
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
            server_id="drift-high-score",
            name="Drift High Score",
            trust_score=90,
            risk_tier="HIGH_RISK_ISOLATED",
            verdict="MISMATCH",
            last_assessed=datetime.now(timezone.utc),
        )
    )
    s.add(
        McpServerRegistry(
            server_id="drift-low-score",
            name="Drift Low Score",
            trust_score=10,
            risk_tier="TRUSTED_GENERAL",
            verdict="MISMATCH",
            last_assessed=datetime.now(timezone.utc),
        )
    )
    s.add(
        McpServerRegistry(
            server_id="drift-mid-score",
            name="Drift Mid Score",
            trust_score=50,
            risk_tier="TRUSTED_GENERAL",
            verdict="MISMATCH",
            last_assessed=datetime.now(timezone.utc),
        )
    )
    s.add(
        McpServerRegistry(
            server_id="drift-consistent-score",
            name="Drift Consistent Score",
            trust_score=70,
            risk_tier="HIGH_RISK_ISOLATED",
            verdict="MATCH",
            last_assessed=datetime.now(timezone.utc),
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
    response = client.get("/api/registry/trust-score-tier-drift")
    assert response.status_code == 200, response.text

    body = response.json()
    assert isinstance(body.get("bands"), list), body
    assert isinstance(body.get("mismatch_count"), int), body
    assert body["mismatch_count"] >= 2, body

    mismatches = body.get("mismatches")
    assert isinstance(mismatches, list), body
    mismatch_ids = {
        item.get("server_id")
        for item in mismatches
        if isinstance(item, dict)
    }
    assert "drift-high-score" in mismatch_ids, body
    assert "drift-low-score" in mismatch_ids, body

    def contains_mismatch_key(value: object) -> bool:
        if isinstance(value, dict):
            return any(
                "mismatch" in str(key).lower() or contains_mismatch_key(item)
                for key, item in value.items()
            )
        if isinstance(value, (list, tuple)):
            return any(contains_mismatch_key(item) for item in value)
        return False

    assert contains_mismatch_key(body["bands"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)