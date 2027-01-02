"""Acceptance self-test for ask_corpus_term_key_inventory_api."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import AskCorpusDoc

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            AskCorpusDoc(
                server_id="srv1",
                snippet="First document",
                terms={"shared": "alpha", "first": "one"},
                content_hash="hash-1",
                indexed_at=datetime(2024, 1, 1),
            ),
            AskCorpusDoc(
                server_id="srv2",
                snippet="Second document",
                terms={"shared": "beta", "second": "two"},
                content_hash="hash-2",
                indexed_at=datetime(2024, 1, 2),
            ),
            AskCorpusDoc(
                server_id="srv3",
                snippet="Third document",
                terms={"shared": "gamma"},
                content_hash="hash-3",
                indexed_at=datetime(2024, 1, 3),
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
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/ask/corpus/term-keys")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_documents"] == 3, body
    shared = next(item for item in body["keys"] if item["key"] == "shared")
    assert shared["documents"] == 3, body
    assert shared["distinct_servers"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)