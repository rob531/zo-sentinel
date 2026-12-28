"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
Seeds the AskCorpusDoc table, calls the endpoint and validates the response.
"""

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
    from app.models import Base, AskCorpusDoc

    from .router import router

    # ------------------------------------------------------------------ #
    # In‑memory SQLite engine and session factory
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed data
    # ------------------------------------------------------------------ #
    now = datetime.utcnow()
    dup_hash = "dup_hash"

    docs = [
        # 0.5 day old, duplicate hash, server srv1
        AskCorpusDoc(
            server_id="srv1",
            indexed_at=now - timedelta(hours=12),
            content_hash=dup_hash,
            snippet="doc1",
            terms="term1",
        ),
        # 2 days old, duplicate hash, server srv2
        AskCorpusDoc(
            server_id="srv2",
            indexed_at=now - timedelta(days=2),
            content_hash=dup_hash,
            snippet="doc2",
            terms="term2",
        ),
        # 10 days old, unique hash, server srv3
        AskCorpusDoc(
            server_id="srv3",
            indexed_at=now - timedelta(days=10),
            content_hash="hash3",
            snippet="doc3",
            terms="term3",
        ),
        # 40 days old, unique hash, server srv4
        AskCorpusDoc(
            server_id="srv4",
            indexed_at=now - timedelta(days=40),
            content_hash="hash4",
            snippet="doc4",
            terms="term4",
        ),
    ]

    sess = TestingSession()
    sess.add_all(docs)
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override for get_session
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # FastAPI app with router
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Test client request
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/ask-corpus/indexed-at-age-buckets?days=365")
    assert response.status_code == 200, response.text
    body = response.json()

    # ------------------------------------------------------------------ #
    # Assertions
    # ------------------------------------------------------------------ #
    total_docs = sum(bucket.get("docs", 0) for bucket in body.get("buckets", []))
    assert total_docs == 4, f"expected 4 docs across buckets, got {total_docs}"

    dup_entry = next(
        (d for d in body.get("duplicate_content_hashes", []) if d.get("content_hash") == dup_hash),
        None,
    )
    assert dup_entry is not None, "duplicate content_hash not reported"
    assert dup_entry.get("doc_count") == 2, f"expected duplicate count 2, got {dup_entry.get('doc_count')}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)