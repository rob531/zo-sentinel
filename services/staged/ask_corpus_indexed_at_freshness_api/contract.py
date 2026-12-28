from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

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

    now = datetime.utcnow()
    s = TestingSession()
    s.add(
        AskCorpusDoc(
            server_id="srv-fresh-1",
            snippet="fresh one",
            terms="fresh",
            content_hash="hash-duplicate",
            indexed_at=now - timedelta(days=1),
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="srv-fresh-2",
            snippet="fresh two",
            terms="fresh",
            content_hash="hash-duplicate",
            indexed_at=now - timedelta(days=2),
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="srv-old",
            snippet="old document",
            terms="old",
            content_hash="hash-unique",
            indexed_at=now - timedelta(days=40),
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
    response = client.get("/api/ask-corpus/freshness?days=30")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["days"] == 30, body
    assert body["total_docs"] == 3, body
    assert body["indexed_in_window"] == 2, body
    assert body["stale_docs"] == 1, body
    assert body["duplicate_hash_docs"] == 1, body
    assert len(body["recent"]) == 10 or len(body["recent"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)