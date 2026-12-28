"""Acceptance self-test for ask_corpus_snippet_length_distribution."""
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
    from app.models import AskCorpusDoc

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        AskCorpusDoc(
            server_id="contract-1",
            snippet="one",
            terms=["alpha"],
            content_hash="contract-hash-1",
            indexed_at=datetime.now(timezone.utc),
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="contract-2",
            snippet="one two three",
            terms=["alpha", "beta"],
            content_hash="contract-hash-2",
            indexed_at=datetime.now(timezone.utc),
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="contract-3",
            snippet=" ".join(["word"] * 25),
            terms=["alpha", "beta", "gamma", "delta", "epsilon"],
            content_hash="contract-hash-3",
            indexed_at=datetime.now(timezone.utc),
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="contract-4",
            snippet=" ".join(["word"] * 200),
            terms=["t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8", "t9", "t10"],
            content_hash="contract-hash-4",
            indexed_at=datetime.now(timezone.utc),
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
    response = client.get("/api/corpus/snippet-length-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_docs"] == 4, body
    assert sum(item["count"] for item in body["snippet_word_buckets"]) == 4, body
    assert next(
        item["count"]
        for item in body["snippet_word_buckets"]
        if item["bucket"] == "21-100"
    ) == 1, body
    assert body["terms_per_doc"]["max"] == 10, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)