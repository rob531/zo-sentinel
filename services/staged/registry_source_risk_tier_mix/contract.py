"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.registry_source_risk_tier_mix.contract
"""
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

    session = TestingSession()
    session.add(
        McpServerRegistry(
            server_id="srv1",
            name="A",
            registry_source="registry-a",
            risk_tier="HIGH_RISK_ISOLATED",
            trust_score=0.91,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv2",
            name="B",
            registry_source="registry-a",
            risk_tier="TRUSTED_GENERAL",
            trust_score=0.80,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv3",
            name="C",
            registry_source="registry-b",
            risk_tier="CAUTION_LIMITED",
            trust_score=0.55,
        )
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
    response = client.get("/api/registry/sources/tier-mix")
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["sources"]) == 2, body

    source_a = next(
        source for source in body["sources"] if source["registry_source"] == "registry-a"
    )
    assert source_a["tiers"].get("HIGH_RISK_ISOLATED") == 1, body
    assert source_a["tiers"].get("TRUSTED_GENERAL") == 1, body
    assert isinstance(source_a["mean_trust_score"], (float, type(None))), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)