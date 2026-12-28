"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.ask_corpus_terms_per_doc_distribution.contract
"""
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
    from app.models import AskCorpusDoc, Base

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        AskCorpusDoc(
            server_id="srv1",
            content_hash="hash1",
            snippet="first document",
            terms=["common"],
            indexed_at=datetime.now(timezone.utc),
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="srv2",
            content_hash="hash2",
            snippet="second document",
            terms=["common", "term2", "term3", "term4"],
            indexed_at=datetime.now(timezone.utc),
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="srv3",
            content_hash="hash3",
            snippet="third document",
            terms=["common", "term5", "term6", "term7", "term8", "term9"],
            indexed_at=datetime.now(timezone.utc),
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

    c = TestClient(app)
    r = c.get("/api/ask/corpus/terms")
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["total_docs"] == 3, body
    assert body["docs_with_terms"] == 3, body
    assert sum(item["count"] for item in body["terms_per_doc_histogram"]) == 3, body
    assert 3.0 <= body["avg_terms_per_doc"] <= 3.7, body
    assert any(
        item["term"] == "common" and item["docs"] == 3
        for item in body["top_terms"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)