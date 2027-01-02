"""Acceptance self-test for the ask_corpus_terms_key_inventory_api service."""
from __future__ import annotations

import sys


def run() -> bool:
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
    Base.metadata.create_all(engine, tables=[AskCorpusDoc.__table__])
    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    session = TestingSession()
    session.add(
        AskCorpusDoc(
            server_id="doc-1",
            terms={"a": 1, "b": 2},
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="doc-2",
            terms={"a": 1, "b": 2},
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="doc-3",
            terms={"a": 3},
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="doc-4",
            terms=None,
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
    response = client.get("/api/ask-corpus/terms-key-inventory")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_docs"] == 4, body
    assert body["empty_terms"] == 1, body

    key_counts = {item["key"]: item["count"] for item in body["key_counts"]}
    assert key_counts.get("a") == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)