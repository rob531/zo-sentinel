"""Acceptance self-test for the ask corpus terms rollup API."""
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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    try:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="srv1",
                    snippet="Example document one",
                    terms=["Alpha", "  BETA  "],
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="srv2",
                    snippet="Example document two",
                    terms=["alpha", "Gamma"],
                    content_hash="hash-2",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="srv3",
                    snippet="Example document three",
                    terms=["ALPHA", "Delta"],
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="srv4",
                    snippet="Example document four",
                    terms=["Beta", "Gamma"],
                    content_hash="hash-4",
                    indexed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/ask-corpus/terms/rollup")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["corpus_doc_count"] == 4, body
    assert body["distinct_server_count"] == 4, body
    assert body["duplicate_hash_groups"] >= 1, body

    terms = body["terms"]
    assert terms, body
    assert all(term["term"] == term["term"].lower() for term in terms), body
    assert all(
        terms[index]["doc_count"] >= terms[index + 1]["doc_count"]
        for index in range(len(terms) - 1)
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)