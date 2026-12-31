"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.ask_corpus_doc_size_api.contract
"""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import AskCorpusDoc, Base

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            AskCorpusDoc(
                server_id="srv-1",
                content_hash="hash-1",
                indexed_at=datetime.now(timezone.utc),
                snippet="x" * 50,
                terms=[],
            ),
            AskCorpusDoc(
                server_id="srv-2",
                content_hash="hash-2",
                indexed_at=datetime.now(timezone.utc),
                snippet="x" * 300,
                terms=[],
            ),
            AskCorpusDoc(
                server_id="srv-3",
                content_hash="hash-3",
                indexed_at=datetime.now(timezone.utc),
                snippet="x" * 900,
                terms=[],
            ),
            AskCorpusDoc(
                server_id="srv-4",
                content_hash="hash-4",
                indexed_at=datetime.now(timezone.utc),
                snippet="x" * 5000,
                terms=[],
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
    if not any(
        getattr(route, "path", "").startswith("/api/")
        for route in getattr(router, "routes", [])
    ):
        app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/corpus/doc-size")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_docs"] == 4, body
    assert body["servers"] == 4, body
    assert body["median_snippet_chars"] == 450, body

    buckets = {item["bucket"]: item["count"] for item in body["buckets"]}
    assert buckets["0-200"] == 1, body
    assert buckets["201-500"] == 1, body
    assert buckets["501-2000"] == 1, body
    assert buckets["2001+"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)