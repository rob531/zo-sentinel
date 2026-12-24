"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
seeds the required data, and asserts that the endpoint returns the expected
schema and values.
"""
from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, AskCorpusDoc

    from .router import router

    # In‑memory SQLite engine
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # Seed data: 5 rows, two duplicate content_hash groups (2 and 3 rows)
    s = TestingSession()
    now = datetime.utcnow()
    rows = [
        AskCorpusDoc(
            server_id="srv1",
            snippet="s1",
            terms="t1",
            content_hash="hash_a",
            indexed_at=now,
        ),
        AskCorpusDoc(
            server_id="srv2",
            snippet="s2",
            terms="t2",
            content_hash="hash_a",
            indexed_at=now,
        ),
        AskCorpusDoc(
            server_id="srv3",
            snippet="s3",
            terms="t3",
            content_hash="hash_b",
            indexed_at=now,
        ),
        AskCorpusDoc(
            server_id="srv4",
            snippet="s4",
            terms="t4",
            content_hash="hash_b",
            indexed_at=now,
        ),
        AskCorpusDoc(
            server_id="srv5",
            snippet="s5",
            terms="t5",
            content_hash="hash_b",
            indexed_at=now,
        ),
    ]
    s.add_all(rows)
    s.commit()
    s.close()

    # Dependency override to use the testing session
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
    resp = client.get("/api/ask-corpus/duplicate-content")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Expected assertions
    assert body["total_rows"] == 5, body
    assert body["duplicate_groups"] == 2, body
    assert body["duplicate_rows"] == 5, body
    ratio = body["duplicate_ratio"]
    assert 0.0 <= ratio <= 1.0, body
    top = body["top_hashes"]
    assert isinstance(top, list) and len(top) > 0, body
    assert top[0]["rows"] == 3, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)