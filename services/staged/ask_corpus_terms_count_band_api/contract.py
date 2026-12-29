"""Acceptance self-test for ask_corpus_terms_count_band_api."""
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
    session.add_all(
        [
            AskCorpusDoc(
                server_id="server-zero",
                snippet="zero terms",
                terms=[],
                content_hash="hash-zero",
                indexed_at=datetime.now(timezone.utc),
            ),
            AskCorpusDoc(
                server_id="server-two",
                snippet="two terms",
                terms=["alpha", "beta"],
                content_hash="hash-two",
                indexed_at=datetime.now(timezone.utc),
            ),
            AskCorpusDoc(
                server_id="server-five",
                snippet="five terms",
                terms=["one", "two", "three", "four", "five"],
                content_hash="hash-five",
                indexed_at=datetime.now(timezone.utc),
            ),
            AskCorpusDoc(
                server_id="server-thirty",
                snippet="thirty terms",
                terms=[f"term-{i}" for i in range(30)],
                content_hash="hash-shared",
                indexed_at=datetime.now(timezone.utc),
            ),
        ]
    )
    session.commit()
    session.close()

    session.add(
        AskCorpusDoc(
            server_id="server-shared",
            snippet="duplicate content",
            terms=[f"other-{i}" for i in range(12)],
            content_hash="hash-shared",
            indexed_at=datetime.now(timezone.utc),
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/ask-corpus/terms-count-band")
        assert response.status_code == 200, response.text
        body = response.json()

    bands = body["bands"]
    assert len(bands) == 5, body
    assert any(
        band["band"] == ">25" and band["count"] >= 1
        for band in bands
    ), body
    assert body["duplicate_content_hashes"] >= 1, body
    assert body["servers"] == 5, body
    assert body["distinct_content_hashes"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)