"""Acceptance self-test for ask_corpus_term_count_profile_api."""
from __future__ import annotations

import sys


def run() -> bool:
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
    AskCorpusDoc.__table__.create(eng, checkfirst=True)
    TestingSession = sessionmaker(bind=eng, autoflush=False)

    s = TestingSession()
    s.add(
        AskCorpusDoc(
            server_id="term-count-1",
            snippet="one term",
            terms=["term-1"],
            content_hash="hash-1",
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="term-count-3",
            snippet="three terms",
            terms=["term-1", "term-2", "term-3"],
            content_hash="hash-3",
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="term-count-25",
            snippet="twenty-five terms",
            terms=[f"term-{i}" for i in range(25)],
            content_hash="hash-25",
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
    response = client.get("/api/ask-corpus/term-count-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_docs"] == 3, body
    assert body["max_terms"] == 25, body
    assert len(body["bands"]) == 6, body
    assert body["bands"][0]["band"] == "0", body
    assert body["bands"][1]["band"] == "1-2", body
    assert body["bands"][1]["count"] == 1, body
    assert body["bands"][2]["count"] == 1, body
    assert body["bands"][5]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)