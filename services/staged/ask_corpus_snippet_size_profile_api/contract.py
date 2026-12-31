"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite database.
Seeds the database, makes a request to the endpoint and validates the
response shape and content.
"""

from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLite in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real application data layer
    from app.db import get_session
    from app.models import Base, AskCorpusDoc

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite engine and create tables
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the database with five AskCorpusDoc rows of varied snippet lengths
    s = TestingSession()
    rows = [
        AskCorpusDoc(
            server_id="srv1",
            content_hash="hash1",
            indexed_at=datetime.utcnow(),
            snippet="a" * 50,   # 0‑200
            terms="t1",
        ),
        AskCorpusDoc(
            server_id="srv2",
            content_hash="hash2",
            indexed_at=datetime.utcnow(),
            snippet="b" * 150,  # 0‑200
            terms="t2",
        ),
        AskCorpusDoc(
            server_id="srv3",
            content_hash="hash3",
            indexed_at=datetime.utcnow(),
            snippet="c" * 250,  # 201‑500
            terms="t3",
        ),
        AskCorpusDoc(
            server_id="srv4",
            content_hash="hash4",
            indexed_at=datetime.utcnow(),
            snippet="d" * 750,  # 501‑1000
            terms="t4",
        ),
        AskCorpusDoc(
            server_id="srv5",
            content_hash="hash5",
            indexed_at=datetime.utcnow(),
            snippet="e" * 1500, # 1001+
            terms="t5",
        ),
    ]
    s.add_all(rows)
    s.commit()
    s.close()

    # ------------------------------------------------------------------ #
    # Dependency override to use the testing session
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # Build FastAPI app with router and override
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute request against the service
    client = TestClient(app)
    response = client.get("/api/ask-corpus/snippet-size-profile")
    assert response.status_code == 200, response.text
    body = response.json()

    # Validate total document count
    assert body.get("total_docs") == 5, body

    # Find the bucket for 0‑200 characters and validate its count
    bucket_0_200 = next(
        (b for b in body.get("buckets", []) if b.get("bucket") == "0-200"),
        None,
    )
    assert bucket_0_200 is not None, f"Missing bucket 0-200 in {body}"
    assert bucket_0_200.get("count") == 2, bucket_0_200

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)