"""Acceptance self-test for ask_corpus_registry_coverage_api."""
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
    from app.models import AskCorpusDoc, Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="coverage-srv-1",
                name="Coverage Server 1",
                registry_source="source-a",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="coverage-srv-2",
                name="Coverage Server 2",
                registry_source="source-a",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="coverage-srv-3",
                name="Coverage Server 3",
                registry_source="source-a",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="coverage-srv-4",
                name="Coverage Server 4",
                registry_source="source-b",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="coverage-srv-5",
                name="Coverage Server 5",
                registry_source="source-b",
                risk_tier="LOW",
            ),
            AskCorpusDoc(
                server_id="coverage-srv-1",
                content_hash="coverage-hash-1",
                terms="one,two",
                indexed_at=now - timedelta(days=8),
            ),
            AskCorpusDoc(
                server_id="coverage-srv-2",
                content_hash="coverage-hash-2",
                terms="two,three",
                indexed_at=now - timedelta(days=1),
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/ask-corpus/registry-coverage")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["totals"]["registry_servers"] == 5, body
    assert body["totals"]["indexed_servers"] == 2, body
    assert body["totals"]["stale_servers"] == 1, body

    sources = {source["registry_source"]: source for source in body["sources"]}
    assert set(sources) == {"source-a", "source-b"}, body
    assert sources["source-a"]["registry_servers"] == 3, body
    assert sources["source-a"]["indexed_servers"] == 2, body
    assert sources["source-a"]["stale_indexed_servers"] == 1, body
    assert sources["source-b"]["registry_servers"] == 2, body
    assert sources["source-b"]["indexed_servers"] == 0, body
    assert sources["source-b"]["stale_indexed_servers"] == 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)