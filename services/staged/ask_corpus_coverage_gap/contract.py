"""Acceptance self-test for the corpus coverage service."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    stale_at = now - timedelta(days=31)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="srv-1", name="Indexed server"))
    session.add(McpServerRegistry(server_id="srv-2", name="Missing server"))
    session.add(McpServerRegistry(server_id="srv-3", name="Another missing server"))
    session.add(
        AskCorpusDoc(
            server_id="srv-1",
            snippet="Indexed corpus content",
            terms="coverage corpus",
            content_hash="hash-srv-1",
            indexed_at=stale_at,
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/ask/corpus-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    totals = body["totals"]
    assert totals["registry_servers"] == 3, body
    assert totals["indexed_servers"] == 1, body
    assert totals["unindexed_servers"] == 2, body
    assert 0 <= totals["coverage_pct"] <= 100, body
    assert len(body["gap_servers"]) == 2, body
    assert all("server_id" in item and "registry_source" in item for item in body["gap_servers"]), body
    assert totals["docs"] == 1, body
    assert totals["stale_docs"] == 1, body
    assert len(body["recent_docs"]) == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)