"""Acceptance self-test for the registry source/risk-tier crosstab API."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    session = testing_session()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="crosstab-1",
                    name="Server 1",
                    registry_source="source-a",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="crosstab-2",
                    name="Server 2",
                    registry_source="source-a",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="crosstab-3",
                    name="Server 3",
                    registry_source="source-a",
                    risk_tier="MEDIUM",
                ),
                McpServerRegistry(
                    server_id="crosstab-4",
                    name="Server 4",
                    registry_source="source-b",
                    risk_tier="LOW",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    response = TestClient(app).get(
        "/api/registry/source-risk-tier-crosstab",
        params={"min_servers": 1},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == {"sources", "unclassified_sources"}, body
    assert body["unclassified_sources"] == 0, body
    assert sum(source["server_count"] for source in body["sources"]) == 4, body

    source_a = next(
        source
        for source in body["sources"]
        if source["registry_source"] == "source-a"
    )
    assert source_a["server_count"] == 3, body
    assert source_a["tiers"] == [
        {"risk_tier": "HIGH", "count": 2, "share": 0.6667},
        {"risk_tier": "MEDIUM", "count": 1, "share": 0.3333},
    ], body
    assert sum(tier["share"] for tier in source_a["tiers"]) == 1.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)