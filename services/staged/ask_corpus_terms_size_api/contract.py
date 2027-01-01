"""Acceptance self-test for the ask-corpus terms-size API."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        AskCorpusDoc(
            server_id="srv-null",
            content_hash="hash-null",
            terms=None,
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="srv-three",
            content_hash="hash-three",
            terms=["alpha", "beta", "gamma"],
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="srv-twelve",
            content_hash="hash-twelve",
            terms=[f"term-{index}" for index in range(12)],
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    with TestClient(app) as client:
        response = client.get("/api/ask-corpus/terms-size")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["servers"] == 3, body
    assert body["distinct_terms"] >= 1, body
    assert sum(bucket["servers"] for bucket in body["buckets"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)