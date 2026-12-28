"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.server_registry_reasoning_coverage_api.contract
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

    s = TestingSession()
    s.add_all(
        [
            McpServerRegistry(
                server_id="srv-1",
                name="Server One",
                registry_source="github",
                url="https://example.test/one",
                description="First test server",
                trust_score=0.91,
                verdict="ALLOW",
                verdict_reasoning="Known publisher and verified metadata",
                confidence=0.95,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-2",
                name="Server Two",
                registry_source="npm",
                url="https://example.test/two",
                description="Second test server",
                trust_score=0.73,
                verdict="ALLOW",
                verdict_reasoning="Verified package provenance",
                confidence=0.88,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-3",
                name="Server Three",
                registry_source="github",
                url="https://example.test/three",
                description="Third test server",
                trust_score=0.42,
                verdict="REVIEW",
                verdict_reasoning="",
                confidence=0.61,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-4",
                name="Server Four",
                registry_source="npm",
                url="https://example.test/four",
                description="Fourth test server",
                trust_score=0.18,
                verdict="BLOCK",
                verdict_reasoning=None,
                confidence=0.84,
                risk_tier="HIGH",
            ),
        ]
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
    target_path = "/api/servers/reasoning-coverage"
    if not any(getattr(route, "path", None) == target_path for route in app.routes):
        app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get(target_path)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_servers"] == 4, body
    assert body["with_reasoning"] == 2, body
    assert body["missing_reasoning"] == 2, body
    assert isinstance(body["coverage_ratio"], float), body
    assert 0.0 <= body["coverage_ratio"] <= 1.0, body
    assert len(body["by_source"]) == 2, body
    assert len(body["by_verdict"]) == 3, body

    scoped = c.get(target_path, params={"registry_source": "github"})
    assert scoped.status_code == 200, scoped.text
    scoped_body = scoped.json()
    assert scoped_body["total_servers"] == 2, scoped_body
    assert scoped_body["with_reasoning"] == 1, scoped_body
    assert scoped_body["missing_reasoning"] == 1, scoped_body
    assert len(scoped_body["by_source"]) == 1, scoped_body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)