"""Acceptance self-test for ask_corpus_index_lag_buckets."""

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
    session.add_all(
        [
            AskCorpusDoc(
                server_id="srv-1",
                content_hash="hash-1",
                indexed_at=datetime(2024, 1, 9, 23, 0, tzinfo=timezone.utc),
            ),
            AskCorpusDoc(
                server_id="srv-2",
                content_hash="hash-2",
                indexed_at=datetime(2024, 1, 9, 22, 0, tzinfo=timezone.utc),
            ),
            AskCorpusDoc(
                server_id="srv-3",
                content_hash="hash-3",
                indexed_at=datetime(2024, 1, 5, 20, 0, tzinfo=timezone.utc),
            ),
            AskCorpusDoc(
                server_id="srv-4",
                content_hash="hash-4",
                indexed_at=datetime(2023, 12, 20, 0, 0, tzinfo=timezone.utc),
            ),
        ]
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

    client = TestClient(app)
    response = client.get(
        "/api/ask/corpus/index-lag-buckets",
        params={"now": "2024-01-10T00:00:00Z"},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    buckets = {item["bucket"]: item["count"] for item in body["buckets"]}
    assert buckets.get("0-24h") == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)