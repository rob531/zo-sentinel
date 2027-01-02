"""Acceptance self-test for the Ask corpus terms-count distribution service."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            AskCorpusDoc(
                server_id="ask-dist-empty",
                snippet="empty",
                terms=[],
                content_hash="hash-empty",
                indexed_at=now,
            ),
            AskCorpusDoc(
                server_id="ask-dist-two",
                snippet="two",
                terms=["alpha", "beta"],
                content_hash="hash-two",
                indexed_at=now,
            ),
            AskCorpusDoc(
                server_id="ask-dist-ten",
                snippet="ten",
                terms=[f"term-{index}" for index in range(10)],
                content_hash="hash-ten",
                indexed_at=now,
            ),
            AskCorpusDoc(
                server_id="ask-dist-null",
                snippet="null",
                terms=None,
                content_hash="hash-null",
                indexed_at=now,
            ),
            AskCorpusDoc(
                server_id="ask-dist-malformed",
                snippet="malformed",
                terms="not-valid-json",
                content_hash="hash-malformed",
                indexed_at=now,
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
    app.dependency_overrides[get_session] = _override

    with TestClient(app) as client:
        response = client.get("/api/ask/corpus/terms-distribution")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_docs"] == 5, body
        assert body["malformed_docs"] >= 1, body
        zero_bucket = next(
            bucket for bucket in body["buckets"] if bucket["label"] == "0"
        )
        assert zero_bucket["count"] >= 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)