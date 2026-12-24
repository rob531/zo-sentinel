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
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-1",
                name="Acme Tool",
                registry_source="public",
                risk_tier="HIGH",
                url="https://acme.example/tool",
            ),
            McpServerRegistry(
                server_id="srv-2",
                name="  acme tool  ",
                registry_source="private",
                risk_tier="LOW",
                url="https://acme.example/tool-copy",
            ),
            McpServerRegistry(
                server_id="srv-3",
                name="Unique One",
                registry_source="public",
                risk_tier="MEDIUM",
                url="https://unique.example/one",
            ),
            McpServerRegistry(
                server_id="srv-4",
                name="Unique Two",
                registry_source="public",
                risk_tier="LOW",
                url="https://unique.example/two",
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
    response = client.get("/api/reports/registry/duplicate-name-clusters")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_registry_rows"] == 4, body
    assert len(body["duplicate_clusters"]) == 1, body

    cluster = body["duplicate_clusters"][0]
    assert cluster["name_key"] == "acme tool", body
    assert cluster["cluster_size"] == 2, body
    assert set(cluster["server_ids"]) == {"srv-1", "srv-2"}, body
    assert set(cluster["registry_sources"]) == {"public", "private"}, body
    assert set(cluster["risk_tiers"]) == {"HIGH", "LOW"}, body
    assert cluster["spans_multiple_tiers"] is True, body
    assert body["affected_servers"] == 2, body
    assert body["largest_cluster_size"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)